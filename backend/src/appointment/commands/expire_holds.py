"""Expire undecided booking holds.

Run periodically to expire booking requests whose decision window
(booking_expires_at) passed without the owner deciding. For each
expired hold the remote calendar event is deleted first — the same end
state as a rejection, so the held time is freed — and only then is the
slot marked expired and the owner and booker notified. If the remote
delete fails, the slot stays requested (undecided) and the failure is
logged, so the database never claims an expiry the calendar doesn't
reflect; the next run retries it. A hold event that is already gone
counts as deleted: the cleanup goal is met and the slot expires.
"""

import logging
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from ..database import models, repo
from ..dependencies.database import get_engine_and_session, get_redis
from ..dependencies.google import get_google_client
from ..main import _common_setup


class _ImmediateTasks:
    """Stand-in for FastAPI's BackgroundTasks outside a request cycle:
    tasks run immediately, in-process."""

    def add_task(self, func, *args, **kwargs):
        func(*args, **kwargs)


def _expire_hold(db, slot, redis, google_client) -> bool:
    """Expire a single hold. Returns True when the slot was expired.

    The remote hold event is deleted before any state change; a failed
    delete leaves the slot untouched and returns False. The delete and
    the status transition run under the per-slot lock shared with the
    booking decision endpoint, and the slot is re-read under that lock,
    so a decision racing the cleanup cannot have its confirmed event
    deleted from under it.
    """
    from ..controller.apis.google_client import SendUpdates
    from ..controller.calendar import Tools
    from ..exceptions.calendar import EventNotFoundException
    from ..routes.schedule import delete_remote_event
    from ..tasks.emails import send_hold_expired_email
    from ..tasks.locks import TaskLockFailed, slot_lock

    try:
        with slot_lock(redis, slot.id):
            # Re-read under the lock: the copy loaded by get_expired_holds
            # may predate a decision committed in the meantime.
            slot = repo.slot.get_for_update(db, slot.id)
            if slot is None or slot.booking_status != models.BookingStatus.requested:
                # Only undecided holds expire; never touch a decided slot.
                return False

            appointment = slot.appointment
            if appointment is None:
                logging.error(f'Expired hold slot {slot.id} has no appointment; leaving it undecided.')
                return False

            calendar = appointment.calendar
            subscriber = repo.subscriber.get(db, calendar.owner_id)
            if subscriber is None:
                logging.error(f'Expired hold slot {slot.id} has no owning subscriber; leaving it undecided.')
                return False

            # Delete the remote HOLD event first — the same end state as a reject.
            uuid = appointment.external_id if appointment.external_id else str(appointment.uuid)
            use_google_invite = (
                calendar.provider == models.CalendarProvider.google and os.getenv('GOOGLE_INVITE_ENABLED') == 'True'
            )
            send_updates = SendUpdates.ALL if use_google_invite else SendUpdates.NONE
            try:
                delete_remote_event(uuid, calendar, subscriber, db, redis, google_client, send_updates=send_updates)
            except EventNotFoundException:
                # The hold event is already gone — the owner removed it,
                # or an earlier run deleted it but failed before the
                # commit. The cleanup goal is met, so expire the slot
                # instead of retrying the delete forever.
                logging.info(f'Remote event for expired hold slot {slot.id} no longer exists; expiring the slot.')
            except Exception as e:
                logging.error(
                    f'Could not delete remote event for expired hold slot {slot.id}; leaving it undecided: {e}'
                )
                return False

            expired_slot = repo.slot.expire(db, slot.id)
            if expired_slot is None:
                # The slot was decided concurrently; nothing more to do.
                return False
    except TaskLockFailed:
        # A decision (or another expiry run) is handling this slot right
        # now; leave it undecided for the next run instead of racing it.
        logging.info(f'Skipping expired hold slot {slot.id}; a decision or expiry is already in progress.')
        return False

    schedule_name = slot.schedule.name if slot.schedule else appointment.title
    subscriber_tz = ZoneInfo(subscriber.timezone) if subscriber.timezone else timezone.utc
    date = slot.start.replace(tzinfo=timezone.utc).astimezone(subscriber_tz)

    # Notify the owner through the booking-mail path
    send_hold_expired_email(
        name=slot.attendee.name,
        email=slot.attendee.email,
        date=date,
        duration=slot.duration,
        to=subscriber.preferred_email,
        schedule_name=schedule_name,
        lang=subscriber.language,
    )

    # Notify the booker, with a cancellation vevent for the released hold
    Tools().send_expired_vevent(
        _ImmediateTasks(),
        appointment,
        slot,
        subscriber,
        slot.attendee,
        schedule_name=schedule_name,
    )

    return True


def run():
    _common_setup()

    _, SessionLocal = get_engine_and_session()
    db = SessionLocal()

    expired = 0
    failed = 0
    try:
        redis = get_redis()
        google_client = get_google_client()

        holds = repo.slot.get_expired_holds(db, datetime.now())
        for slot in holds:
            if _expire_hold(db, slot, redis, google_client):
                expired += 1
            else:
                failed += 1

        if expired:
            logging.info(f'Expired {expired} undecided booking hold(s).')
        if failed:
            logging.warning(f'{failed} expired booking hold(s) could not be expired and remain undecided.')
    finally:
        db.close()

    return expired, failed
