"""Tests for the expired-hold consumer (commands/expire_holds.py).

The consumer expires booking requests whose decision window
(booking_expires_at) lapsed undecided: it deletes the remote hold
event first, then marks the slot expired and notifies owner + booker.
A failed remote delete must leave the slot undecided.
"""

from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest

from defines import TEST_USER_ID

from appointment.commands import expire_holds
from appointment.database import models, repo
from appointment.exceptions.calendar import EventNotFoundException


def _make_hold(
    with_db,
    make_caldav_calendar,
    make_schedule,
    make_appointment,
    make_appointment_slot,
    make_attendee,
    booking_status=models.BookingStatus.requested,
    booking_expires_at=None,
    booking_tkn='abcd',
):
    with with_db() as db:
        subscriber = repo.subscriber.get(db, TEST_USER_ID)
    calendar = make_caldav_calendar(subscriber.id, connected=True)
    schedule = make_schedule(calendar_id=calendar.id, active=True)
    attendee = make_attendee()
    appointment = make_appointment(calendar.id, status=models.AppointmentStatus.opened, slots=[])
    slot = make_appointment_slot(
        appointment_id=appointment.id,
        attendee_id=attendee.id,
        booking_status=booking_status,
        booking_tkn=booking_tkn,
        booking_expires_at=booking_expires_at,
    )[0]
    with with_db() as db:
        db.add(slot)
        slot.schedule_id = schedule.id
        db.commit()
        db.refresh(slot)
    return slot


@pytest.fixture()
def patched_consumer(monkeypatch):
    """Patch the consumer's remote-delete + mail seams; record calls."""
    calls = {'delete': [], 'owner_mail': [], 'booker_vevent': []}

    def fake_delete(uid, calendar, subscriber, db, redis, google_client, send_updates=None):
        calls['delete'].append(uid)

    def fake_owner_mail(**kwargs):
        calls['owner_mail'].append(kwargs)

    def fake_booker_vevent(self, background_tasks, appointment, slot, organizer, attendee, schedule_name):
        calls['booker_vevent'].append(slot.id)

    monkeypatch.setattr('appointment.routes.schedule.delete_remote_event', fake_delete)
    monkeypatch.setattr('appointment.tasks.emails.send_hold_expired_email', fake_owner_mail)
    monkeypatch.setattr('appointment.controller.calendar.Tools.send_expired_vevent', fake_booker_vevent)
    return calls


class TestGetExpiredHolds:
    def test_selects_only_undecided_expired_holds(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        past = datetime.now() - timedelta(minutes=5)
        future = datetime.now() + timedelta(days=1)

        expired_hold = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=past,
        )
        _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=future,
        )
        _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=None,
        )
        # A confirmed booking with a lapsed stamp is never selected
        _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_status=models.BookingStatus.booked,
            booking_expires_at=past,
        )
        # A pending modification belongs to the modification consumer
        _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_status=models.BookingStatus.modified,
            booking_expires_at=past,
        )

        with with_db() as db:
            holds = repo.slot.get_expired_holds(db, datetime.now())
            assert [slot.id for slot in holds] == [expired_hold.id]


class TestExpireHold:
    def test_expires_hold_and_notifies(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        patched_consumer,
    ):
        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert expire_holds._expire_hold(db, db_slot, None, None) is True

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert db_slot.booking_status == models.BookingStatus.expired
            assert db_slot.booking_tkn is None
            assert db_slot.booking_expires_at is None

        assert len(patched_consumer['delete']) == 1
        assert len(patched_consumer['owner_mail']) == 1
        assert patched_consumer['booker_vevent'] == [slot.id]

    def test_failed_delete_leaves_hold_undecided(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        patched_consumer,
        monkeypatch,
    ):
        def failing_delete(uid, calendar, subscriber, db, redis, google_client, send_updates=None):
            raise Exception('calendar unreachable')

        monkeypatch.setattr('appointment.routes.schedule.delete_remote_event', failing_delete)

        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert expire_holds._expire_hold(db, db_slot, None, None) is False

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert db_slot.booking_status == models.BookingStatus.requested
            assert db_slot.booking_tkn == 'abcd'
            assert db_slot.booking_expires_at is not None

        assert patched_consumer['owner_mail'] == []
        assert patched_consumer['booker_vevent'] == []

    def test_decided_slot_is_never_touched(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        patched_consumer,
    ):
        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_status=models.BookingStatus.booked,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert expire_holds._expire_hold(db, db_slot, None, None) is False

        assert patched_consumer['delete'] == []
        with with_db() as db:
            assert repo.slot.get(db, slot.id).booking_status == models.BookingStatus.booked


class TestRun:
    def test_run_expires_once_and_is_idempotent(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        patched_consumer,
        monkeypatch,
    ):
        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        monkeypatch.setattr(expire_holds, '_common_setup', lambda: None)
        monkeypatch.setattr(expire_holds, 'get_engine_and_session', lambda: (None, with_db))
        monkeypatch.setattr(expire_holds, 'get_redis', lambda: None)
        monkeypatch.setattr(expire_holds, 'get_google_client', lambda: None)

        assert expire_holds.run() == (1, 0)
        # Second run: the hold is already expired, nothing happens again
        assert expire_holds.run() == (0, 0)

        assert len(patched_consumer['delete']) == 1
        assert len(patched_consumer['owner_mail']) == 1
        assert patched_consumer['booker_vevent'] == [slot.id]

        with with_db() as db:
            assert repo.slot.get(db, slot.id).booking_status == models.BookingStatus.expired


class TestTaskRegistration:
    def test_expire_holds_task_is_registered(self):
        # The beat schedule names appointment.tasks.slots.expire_holds;
        # workers only register it if the tasks package imports the
        # slots module (celery autodiscovery loads appointment.tasks).
        import appointment.tasks  # noqa: F401
        from appointment.celery_app import celery

        assert 'appointment.tasks.slots.expire_holds' in celery.tasks


class TestExpireHoldRemoteEventGone:
    def test_missing_remote_event_still_expires(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        patched_consumer,
        monkeypatch,
    ):
        def missing_delete(uid, calendar, subscriber, db, redis, google_client, send_updates=None):
            raise EventNotFoundException()

        monkeypatch.setattr('appointment.routes.schedule.delete_remote_event', missing_delete)

        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert expire_holds._expire_hold(db, db_slot, None, None) is True

        # The event was already gone, so the cleanup goal is met: the
        # slot expires (and notifies) instead of retrying forever.
        with with_db() as db:
            assert repo.slot.get(db, slot.id).booking_status == models.BookingStatus.expired
        assert len(patched_consumer['owner_mail']) == 1
        assert patched_consumer['booker_vevent'] == [slot.id]

    def test_expiry_defers_while_slot_lock_is_held(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        patched_consumer,
    ):
        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        # A redis whose SET NX always fails simulates a decision (or
        # another expiry run) holding this slot's lock right now.
        held_redis = Mock()
        held_redis.set.return_value = False

        with with_db() as db:
            db_slot = repo.slot.get(db, slot.id)
            assert expire_holds._expire_hold(db, db_slot, held_redis, None) is False

        assert patched_consumer['delete'] == []
        with with_db() as db:
            assert repo.slot.get(db, slot.id).booking_status == models.BookingStatus.requested


class TestExpireReReadsStatus:
    def test_expire_honours_a_decision_committed_elsewhere(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        slot = _make_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        with with_db() as db:
            # Load the slot into this session as requested...
            db_slot = repo.slot.get(db, slot.id)
            assert db_slot.booking_status == models.BookingStatus.requested

            # ...then a decision commits booked from another session.
            with with_db() as other_db:
                other_slot = repo.slot.get(other_db, slot.id)
                other_slot.booking_status = models.BookingStatus.booked
                other_db.commit()

            # expire() must re-read instead of trusting the stale copy.
            assert repo.slot.expire(db, slot.id) is None

        with with_db() as db:
            assert repo.slot.get(db, slot.id).booking_status == models.BookingStatus.booked
