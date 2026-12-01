import copy

import sentry_sdk
import logging
import os
import zoneinfo

from sentry_sdk import capture_exception
from sqlalchemy.orm import Session

from ..controller import zoom
from ..controller.calendar import CalDavConnector, Tools, GoogleConnector
from ..controller.apis.google_client import GoogleClient, SendUpdates
from ..controller.google_watch import setup_watch_channel, teardown_watch_channel
from ..controller.auth import signed_url_by_subscriber
from ..database import repo, schemas, models
from ..database.models import (
    Subscriber,
    CalendarProvider,
    random_slug,
    BookingStatus,
    MeetingLinkProviderType,
    ExternalConnectionType,
)
from ..database.schemas import ExternalConnection
from ..dependencies.auth import get_subscriber, get_subscriber_from_schedule_or_signed_url
from ..dependencies.database import get_db, get_redis
from ..dependencies.google import get_google_client
from ..dependencies.zoom import get_zoom_client
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..defines import DATEFMT, FALLBACK_LOCALE
from ..exceptions import validation
from ..exceptions.calendar import EventNotCreatedException, EventNotDeletedException
from ..exceptions.misc import UnexpectedBehaviourWarning
from ..exceptions.validation import (
    RemoteCalendarConnectionError,
    EventCouldNotBeAccepted,
    EventCouldNotBeDeleted,
    ScheduleAvailabilitySlotRequestException,
)
from ..tasks.emails import (
    send_confirmation_email,
    send_zoom_meeting_failed_email,
    send_modify_decision_email,
    send_new_booking_email,
)
from ..l10n import l10n
from slowapi import Limiter
from slowapi.util import get_remote_address
from fastapi import APIRouter, Depends, BackgroundTasks, Request

router = APIRouter()
limiter = Limiter(key_func=get_remote_address)


def is_this_a_valid_booking_time(schedule: models.Schedule, booking_slot: schemas.SlotBase) -> bool:
    """Checks for timezone correctness, weekday and start/end time validity.
    Booking slots are calculated for today utc, while schedule's time may be in the another tz offset"""
    # For now lets only accept utc bookings as that's what our frontend supplies us.
    if booking_slot.start.tzname() != 'UTC':
        logging.error(f'Non-UTC timezone requested: {booking_slot.start}.')
        return False

    # Now we can safely assume start is in UTC time!

    # Check for slot duration correctness
    if booking_slot.duration != schedule.slot_duration:
        return False

    schedule_tzinfo = zoneinfo.ZoneInfo(schedule.timezone)

    # Is the time requested on a day of the week they have disabled?
    # This should be based on the schedule timezone
    booking_slot_start = booking_slot.start.astimezone(schedule_tzinfo)
    iso_weekday = int(booking_slot_start.strftime('%u'))
    if iso_weekday not in schedule.weekdays:
        return False

    # Is the time requested within our booking times?
    today = booking_slot.start.date()
    booking_slot_end = booking_slot_start + timedelta(minutes=schedule.slot_duration)

    if schedule.use_custom_availabilities:
        custom_availabilities = [a for a in schedule.availabilities if a.day_of_week.value == iso_weekday]

        if not custom_availabilities:
            return False

        # Check if booking slot falls within any of the custom availability time ranges
        for availability in custom_availabilities:
            # If our end time is below start time, then it's the next day.
            add_day = 1 if availability.end_time <= availability.start_time else 0

            start_datetime = (
                datetime.combine(today, availability.start_time, tzinfo=schedule_tzinfo) + schedule.timezone_offset
            )
            end_datetime = (
                datetime.combine(today, availability.end_time, tzinfo=schedule_tzinfo)
                + timedelta(days=add_day)
                + schedule.timezone_offset
            )

            # Check if the booking slot fits within this availability window
            if booking_slot_start >= start_datetime and booking_slot_end <= end_datetime:
                return True

        # Booking slot didn't fit within any custom availability
        return False

    # Default behavior (no custom availability): check against schedule's general start/end time
    # If our end time is below start time, then it's the next day.
    add_day = 1 if schedule.end_time <= schedule.start_time else 0

    # We need to compare in local time
    start_datetime = datetime.combine(today, schedule.start_time, tzinfo=schedule_tzinfo) + schedule.timezone_offset
    end_datetime = (
        datetime.combine(today, schedule.end_time, tzinfo=schedule_tzinfo)
        + timedelta(days=add_day)
        + schedule.timezone_offset
    )

    too_early = booking_slot_start < start_datetime
    too_late = booking_slot_end > end_datetime

    if too_early or too_late:
        return False

    return True


@router.post('/', response_model=schemas.Schedule)
def create_calendar_schedule(
    schedule: schemas.ScheduleValidationIn,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
    google_client: GoogleClient = Depends(get_google_client),
):
    """endpoint to add a new schedule for a given calendar"""
    if not repo.calendar.exists(db, calendar_id=schedule.calendar_id):
        raise validation.CalendarNotFoundException()
    if not repo.calendar.is_owned(db, calendar_id=schedule.calendar_id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()
    if not repo.calendar.is_connected(db, calendar_id=schedule.calendar_id):
        raise validation.CalendarNotConnectedException()
    # Only one schedule per subscriber is supported for now
    if repo.schedule.get_by_subscriber(db, subscriber.id):
        raise validation.ScheduleAlreadyExistsException()
    if schedule.slug and repo.schedule.slug_taken(db, schedule.slug, subscriber.id):
        raise validation.ScheduleSlugTakenException()

    db_schedule = repo.schedule.create(db=db, schedule=schedule)

    if os.getenv('GOOGLE_INVITE_ENABLED') == 'True':
        _sync_watch_channels(db, google_client, subscriber, schedule.calendar_id)

    return db_schedule


@router.get('/', response_model=list[schemas.Schedule])
def read_schedules(db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber)):
    """Gets all of the available schedules for the logged in subscriber"""
    return repo.schedule.get_by_subscriber(db, subscriber_id=subscriber.id)


@router.get('/availability_for_day', response_model=list[schemas.SlotOut], tags=['no-cache'])
def read_schedule_availability_for_day(
    date: str,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
    redis=Depends(get_redis),
    google_client: GoogleClient = Depends(get_google_client),
):
    """Returns the subscriber's available slots for a single day.

    Used by the bookings view when modifying an appointment: the owner picks
    the new time from the same availability that bookers see. Like the public
    availability flow, only the first schedule is processed for now.
    """
    try:
        day = datetime.strptime(date, DATEFMT)
    except ValueError:
        raise validation.SlotNotFoundException()

    # Raise a schedule not found exception if the schedule owner does not have a timezone set.
    if subscriber.timezone is None:
        raise validation.ScheduleNotFoundException()

    schedules = repo.schedule.get_by_subscriber(db, subscriber_id=subscriber.id)

    try:
        schedule = schedules[0]  # for now we only process the first existing schedule
    except IndexError:
        raise validation.ScheduleNotActive()

    # check if schedule is enabled
    if not schedule.active:
        raise validation.ScheduleNotActive()

    # check if calendar is connected, if its not then its a schedule not active error
    if not schedule.calendar or not schedule.calendar.connected:
        raise validation.ScheduleNotActive()

    calendars = repo.calendar.get_by_subscriber(db, subscriber.id, False)

    if not calendars or len(calendars) == 0:
        raise validation.CalendarNotFoundException()

    # calculate theoretically possible slots from schedule config for that day
    available_slots = Tools.available_slots_from_schedule(schedule, day)

    # get all events from all connected calendars in scheduled date range
    try:
        existing_slots = Tools.existing_events_for_schedule(schedule, calendars, subscriber, google_client, db, redis)
    except Exception:
        raise RemoteCalendarConnectionError()

    actual_slots = Tools.events_roll_up_difference(available_slots, existing_slots)

    # Only return the slots that are actually free
    free_slots = [slot for slot in actual_slots if slot.booking_status == models.BookingStatus.none]

    # Transform free slots (SlotBase) to SlotOut objects
    # To filter out sensitive fields like meeting_link_id / meeting_link_url
    return [schemas.SlotOut(**slot.model_dump(), id=getattr(slot, 'id', None)) for slot in free_slots]


@router.get('/{id}', response_model=schemas.Schedule)
def read_schedule(
    id: int,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
):
    """Gets information regarding a specific schedule
    TODO: Currently unused, but we'll need it soon."""
    schedule = repo.schedule.get(db, schedule_id=id)
    if schedule is None:
        raise validation.ScheduleNotFoundException()
    if not repo.schedule.is_owned(db, schedule_id=id, subscriber_id=subscriber.id):
        raise validation.ScheduleNotAuthorizedException()
    return schedule


@router.put('/{id}', response_model=schemas.Schedule)
def update_schedule(
    id: int,
    schedule: schemas.ScheduleValidationIn,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
    google_client: GoogleClient = Depends(get_google_client),
):
    """endpoint to update an existing schedule for authenticated subscriber"""
    if not repo.schedule.exists(db, schedule_id=id):
        raise validation.ScheduleNotFoundException()
    if not repo.schedule.is_owned(db, schedule_id=id, subscriber_id=subscriber.id):
        raise validation.ScheduleNotAuthorizedException()
    if not repo.calendar.exists(db, calendar_id=schedule.calendar_id):
        raise validation.CalendarNotFoundException()
    if not repo.calendar.is_owned(db, calendar_id=schedule.calendar_id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()
    if not repo.calendar.is_connected(db, calendar_id=schedule.calendar_id):
        raise validation.CalendarNotConnectedException()
    if (
        schedule.meeting_link_provider == MeetingLinkProviderType.zoom
        and subscriber.get_external_connection(ExternalConnectionType.zoom) is None
    ):
        raise validation.ZoomNotConnectedException()

    # If slug isn't provided, make it null in db
    if not schedule.slug:
        schedule.slug = None

    # Check valid custom availability
    if schedule.use_custom_availabilities and not repo.schedule.all_availability_is_valid(schedule):
        raise validation.InvalidAvailabilityException()

    if schedule.slug and not repo.schedule.slug_available_for_schedule(db, schedule.slug, id):
        _log_slug_conflict(db, subscriber.id, id, schedule.slug)
        raise validation.ScheduleSlugTakenException()

    result = repo.schedule.update(db=db, schedule=schedule, schedule_id=id)

    if os.getenv('GOOGLE_INVITE_ENABLED') == 'True':
        _sync_watch_channels(db, google_client, subscriber, schedule.calendar_id)

    return result


def _log_slug_conflict(db: Session, owner_id: int, schedule_id: int, slug: str) -> None:
    """Helped to log slug conflict to Sentry"""
    if not os.getenv('SENTRY_DSN'):
        return

    schedules_for_owner = repo.schedule.get_by_subscriber(db, owner_id)

    sentry_sdk.set_context(
        'schedule_slug_conflict',
        {
            'schedule_id': schedule_id,
            'owner_id': owner_id,
            'conflicting_schedule_id': repo.schedule.find_conflicting_schedule_id(db, slug, schedule_id),
            'schedule_count_for_owner': len(schedules_for_owner),
            'schedule_ids_for_owner': [s.id for s in schedules_for_owner],
            'slug_length': len(slug),
        },
    )
    sentry_sdk.capture_message('Schedule update rejected: slug already taken', level='warning')


def _sync_watch_channels(db: Session, google_client: GoogleClient, subscriber: Subscriber, default_calendar_id: int):
    """Ensure a watch channel exists only for the schedule's default Google calendar.
    Tears down channels on any other Google calendars for this subscriber."""
    calendars = repo.calendar.get_by_subscriber(db, subscriber.id, provider=CalendarProvider.google)
    for cal in calendars:
        if cal.id == default_calendar_id:
            setup_watch_channel(db, google_client, cal)
        else:
            teardown_watch_channel(db, cal)


@router.post('/public/availability', response_model=schemas.AppointmentOut, tags=['no-cache'])
@limiter.limit('20/minute')
def read_schedule_availabilities(
    request: Request,
    subscriber: Subscriber = Depends(get_subscriber_from_schedule_or_signed_url),
    db: Session = Depends(get_db),
    redis=Depends(get_redis),
    google_client: GoogleClient = Depends(get_google_client),
):
    """Returns the calculated availability for the first schedule from a subscribers public profile link"""
    # Raise a schedule not found exception if the schedule owner does not have a timezone set.
    if subscriber.timezone is None:
        raise validation.ScheduleNotFoundException()

    schedules = repo.schedule.get_by_subscriber(db, subscriber_id=subscriber.id)

    try:
        schedule = schedules[0]  # for now we only process the first existing schedule
    except IndexError:
        raise validation.ScheduleNotActive()

    # check if schedule is enabled
    if not schedule.active:
        raise validation.ScheduleNotActive()

    # check if calendar is connected, if its not then its a schedule not active error
    if not schedule.calendar or not schedule.calendar.connected:
        raise validation.ScheduleNotActive()

    calendars = repo.calendar.get_by_subscriber(db, subscriber.id, False)

    if not calendars or len(calendars) == 0:
        raise validation.CalendarNotFoundException()

    # calculate theoretically possible slots from schedule config
    available_slots = Tools.available_slots_from_schedule(schedule)

    # get all events from all connected calendars in scheduled date range
    existing_slots = []

    try:
        existing_slots = Tools.existing_events_for_schedule(schedule, calendars, subscriber, google_client, db, redis)
    except Exception:
        raise RemoteCalendarConnectionError()

    actual_slots = Tools.events_roll_up_difference(available_slots, existing_slots)

    if not actual_slots or len(actual_slots) == 0:
        raise validation.SlotNotFoundException()

    # Transform actual_slots (SlotBase) to SlotOut objects
    # To filter out sensitive fields like meeting_link_id / meeting_link_url
    slot_outs = [schemas.SlotOut(**slot.model_dump(), id=getattr(slot, 'id', None)) for slot in actual_slots]

    # TODO: dedicate an own schema to this endpoint
    return schemas.AppointmentOut(
        title=schedule.name,
        details=schedule.details,
        owner_name=subscriber.name,
        slots=slot_outs,
        slot_duration=schedule.slot_duration,
        booking_confirmation=schedule.booking_confirmation,
        use_custom_availabilities=schedule.use_custom_availabilities,
    )


@router.put('/public/availability/request', tags=['no-cache'])
@limiter.limit('20/minute')
def request_schedule_availability_slot(
    request: Request,
    s_a: schemas.AvailabilitySlotAttendee,
    background_tasks: BackgroundTasks,
    subscriber: Subscriber = Depends(get_subscriber_from_schedule_or_signed_url),
    db: Session = Depends(get_db),
    redis=Depends(get_redis),
    google_client=Depends(get_google_client),
):
    """endpoint to request a time slot for a schedule via public link and send confirmation mail to owner if set"""

    # Raise a schedule not found exception if the schedule owner does not have a timezone set.
    if subscriber.timezone is None:
        raise validation.ScheduleNotFoundException()

    schedules = repo.schedule.get_by_subscriber(db, subscriber_id=subscriber.id)

    try:
        schedule = schedules[0]  # for now we only process the first existing schedule
    except IndexError:
        raise validation.ScheduleNotFoundException()

    # check if schedule is enabled
    if not schedule.active:
        raise validation.ScheduleNotFoundException()

    # get calendar
    calendar = repo.calendar.get(db, calendar_id=schedule.calendar_id)
    if calendar is None:
        raise validation.CalendarNotFoundException()

    # Ensure the request is valid
    if not is_this_a_valid_booking_time(schedule, s_a.slot):
        # Gather the relevant information for debugging, and capture it.
        debug_obj = {
            'schedule': {
                'time_updated': schedule.time_updated,
                'start': schedule.start_time,
                'end': schedule.end_time,
                'local_start': schedule.start_time_local,
                'local_end': schedule.end_time_local,
                'weekdays': schedule.weekdays,
                'slot_duration': schedule.slot_duration,
                'start_date': schedule.start_date,
                'end_date': schedule.end_date,
                'earliest_booking': schedule.earliest_booking,
                'farthest_booking': schedule.farthest_booking,
            },
            'slot': s_a.slot,
            'submitter_timezone': s_a.attendee.timezone,
            'owner_timezone': subscriber.timezone,
        }
        # Raise and catch the unexpected behaviour warning so we can get proper stacktrace in sentry...
        try:
            sentry_sdk.set_extra('debug_object', debug_obj)
            raise UnexpectedBehaviourWarning(message='Invalid booking time warning!', info=debug_obj)
        except UnexpectedBehaviourWarning as ex:
            sentry_sdk.capture_exception(ex)

        raise validation.SlotNotFoundException()

    # check if slot still available, might already be taken at this time
    slot = schemas.SlotBase(**s_a.slot.model_dump())
    if repo.slot.exists_on_schedule(db, slot, schedule.id):
        raise validation.SlotAlreadyTakenException()

    # We need to verify that the time is actually available on the remote calendar
    if calendar.provider == CalendarProvider.google:
        external_connection = calendar.external_connection

        if external_connection is None or external_connection.token is None:
            raise RemoteCalendarConnectionError()

        con = GoogleConnector(
            db=db,
            redis_instance=redis,
            google_client=google_client,
            remote_calendar_id=calendar.user,
            subscriber_id=subscriber.id,
            calendar_id=calendar.id,
            google_tkn=external_connection.token,
        )
    else:
        con = CalDavConnector(
            db=db,
            redis_instance=redis,
            subscriber_id=subscriber.id,
            calendar_id=calendar.id,
            url=calendar.url,
            user=calendar.user,
            password=calendar.password,
        )

    # Ok we need to clear the cache for all calendars, because we need to recheck them.
    con.bust_cached_events(True)
    calendars = repo.calendar.get_by_subscriber(db, subscriber.id, False)
    existing_remote_events = Tools.existing_events_for_schedule(
        schedule, calendars, subscriber, google_client, db, redis
    )
    has_collision = Tools.events_roll_up_difference([slot], existing_remote_events)
    # If we only have booked entries in this list then it means our slot is not available.
    if all(evt.booking_status == BookingStatus.booked for evt in has_collision):
        raise validation.SlotAlreadyTakenException()

    try:
        # create slot in db with token and expiration date
        token = random_slug()
        slot.booking_tkn = token
        slot.booking_expires_at = datetime.now() + timedelta(days=1)
        slot.booking_status = BookingStatus.requested
        slot = repo.slot.add_for_schedule(db, slot, schedule.id)

        # create attendee for this slot
        attendee = repo.slot.add_attendee_to_slot(db, slot.id, s_a.attendee)

        # Create a pending appointment
        owner_language = subscriber.language if subscriber.language is not None else FALLBACK_LOCALE
        use_google_invite = (
            calendar.provider == CalendarProvider.google and os.getenv('GOOGLE_INVITE_ENABLED') == 'True'
        )

        # Google invites skip the HOLD step — the event is created directly and
        # Google sends the invite to the subscriber for accept/decline.
        use_hold = schedule.booking_confirmation and not use_google_invite
        prefix = f'{l10n("event-hold-prefix", lang=owner_language)} ' if use_hold else ''
        title = Tools.default_event_title(slot, subscriber, prefix)
        status = models.AppointmentStatus.opened if schedule.booking_confirmation else models.AppointmentStatus.closed

        appointment = repo.appointment.create(
            db,
            schemas.AppointmentFull(
                title=title,
                details=schedule.details,
                calendar_id=calendar.id,
                duration=slot.duration,
                status=status,
                location_type=schedule.location_type,
                location_url=schedule.location_url,
                meeting_link_provider=schedule.meeting_link_provider,
            ),
        )

        # Update the slot
        slot.appointment_id = appointment.id
        db.add(slot)
        db.commit()
        db.refresh(slot)

        # generate confirm and deny links with encoded booking token and signed owner url
        url = f'{signed_url_by_subscriber(subscriber)}/confirm/{slot.id}/{token}'

        # human readable date in subscribers timezone
        # TODO: handle locale date representation
        date = slot.start.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(subscriber.timezone))

        # If bookings are configured to be confirmed by the owner for this schedule,
        # Create HOLD event in owners calender and send emails to owner for confirmation and attendee for information
        if schedule.booking_confirmation:
            background_tasks.add_task(
                send_confirmation_email,
                url=url,
                attendee_name=attendee.name,
                attendee_email=attendee.email,
                date=date,
                duration=slot.duration,
                schedule_name=schedule.name,
                appointment_slug=appointment.slug,
                to=subscriber.preferred_email,
                lang=subscriber.language,
            )

            event = schemas.Event(
                title=title,
                start=slot.start.replace(tzinfo=timezone.utc),
                end=slot.start.replace(tzinfo=timezone.utc) + timedelta(minutes=slot.duration),
                description=schedule.details or '',
                location=schemas.EventLocation(
                    type=models.LocationType.online,
                    url=schedule.location_url,
                    name=None,
                ),
                uuid=slot.appointment.uuid if slot.appointment else None,
            )

            event = save_remote_event(
                event,
                calendar,
                subscriber,
                slot,
                db,
                redis,
                google_client,
                send_google_notification=use_google_invite,
                booking_confirmation=schedule.booking_confirmation,
            )
            # Add the external id if available
            if appointment and event.external_id:
                repo.appointment.update_external_id(db, appointment, event.external_id)

            if not use_google_invite:
                Tools().send_hold_vevent(
                    background_tasks,
                    slot.appointment,
                    slot,
                    subscriber,
                    slot.attendee,
                    schedule_name=schedule.name,
                )

        # If no confirmation is needed, directly confirm the booking and send invitation mail
        else:
            handle_schedule_availability_decision(
                True, calendar, schedule, subscriber, slot, db, redis, google_client, background_tasks
            )

            # Notify the subscriber that they have a new confirmed booking
            background_tasks.add_task(
                send_new_booking_email,
                name=attendee.name,
                email=attendee.email,
                date=date,
                duration=slot.duration,
                schedule_name=schedule.name,
                to=subscriber.preferred_email,
                lang=subscriber.language,
            )

        # Mini version of slot, so we can grab the newly created slot id for tests
        return schemas.SlotOut(
            id=slot.id,
            slug=appointment.slug,
            start=slot.start,
            duration=slot.duration,
            attendee_id=slot.attendee_id,
        )
    except Exception as ex:
        logging.error('Error in request_schedule_availability_slot: ', ex)

        # Ensure sentry captures the error too!
        if os.getenv('SENTRY_DSN') != '':
            capture_exception(ex)

        raise ScheduleAvailabilitySlotRequestException()


@router.put('/public/availability/booking', response_model=schemas.AvailabilitySlotAttendee, tags=['no-cache'])
def decide_on_schedule_availability_slot(
    data: schemas.AvailabilitySlotConfirmation,
    background_tasks: BackgroundTasks,
    subscriber: Subscriber = Depends(get_subscriber),
    db: Session = Depends(get_db),
    redis=Depends(get_redis),
    google_client: GoogleClient = Depends(get_google_client),
):
    """endpoint to react to owners decision to a request of a time slot of his public link"""
    subscriber_from_url = repo.subscriber.verify_link(db, data.owner_url)

    if not subscriber_from_url or subscriber_from_url.id != subscriber.id:
        raise validation.InvalidLinkException()

    # Raise a schedule not found exception if the schedule owner does not have a timezone set.
    if subscriber.timezone is None:
        raise validation.ScheduleNotFoundException()

    schedules = repo.schedule.get_by_subscriber(db, subscriber_id=subscriber.id)
    try:
        schedule = schedules[0]  # for now we only process the first existing schedule
    except IndexError:
        raise validation.ScheduleNotFoundException()

    # check if schedule is enabled
    if not schedule.active:
        raise validation.ScheduleNotFoundException()

    # get calendar
    calendar = repo.calendar.get(db, calendar_id=schedule.calendar_id)
    if calendar is None:
        raise validation.CalendarNotFoundException()

    # get slot and check if slot exists and is not booked yet and token is the same
    slot = repo.slot.get(db, data.slot_id)
    if (
        not slot
        or not repo.schedule.has_slot(db, schedule.id, slot.id)
        or slot.booking_tkn != data.slot_token
        or slot.booking_status != BookingStatus.requested
    ):
        raise validation.SlotNotFoundException()

    # handle decision, do the actual booking if confirmed and send invitation mail
    handle_schedule_availability_decision(
        data.confirmed, calendar, schedule, subscriber, slot, db, redis, google_client, background_tasks
    )

    return schemas.AvailabilitySlotAttendee(
        slot=schemas.SlotBase(start=slot.start, duration=slot.duration),
        attendee=schemas.AttendeeBase(
            email=slot.attendee.email, name=slot.attendee.name, timezone=slot.attendee.timezone
        ),
    )


def handle_schedule_availability_modify_decision(
    confirmed,
    calendar,
    schedule,
    subscriber,
    slot,
    db,
    redis,
    google_client,
    background_tasks,
):
    """Actual handling of a booker's decision on a proposed modification.

    If confirmed, the remote calendar event is moved to the new time and the
    booker receives an updated invitation.
    If cancelled, the remote calendar event is deleted and the booker
    receives a cancellation notice.
    The owner is notified about the decision either way.
    """
    appointment = slot.appointment
    schedule_name = schedule.name if schedule else appointment.title
    subscriber_tz = ZoneInfo(subscriber.timezone) if subscriber.timezone else timezone.utc

    if confirmed is False:
        # The remote event still sits at the original time, so the
        # cancellation has to reference that time, not the proposed one.
        original_slot = copy.copy(slot)
        if slot.modified_from_start is not None:
            original_slot.start = slot.modified_from_start
        original_date = original_slot.start.replace(tzinfo=timezone.utc).astimezone(subscriber_tz)

        # Delete the booking's Zoom meeting if it has one
        if appointment.meeting_link_provider == MeetingLinkProviderType.zoom and slot.meeting_link_id:
            try:
                zoom_client = get_zoom_client(subscriber)
                zoom_client.delete_meeting(slot.meeting_link_id)
            except Exception as ex:
                sentry_sdk.capture_exception(ex)

        # Delete the remote event at its original time
        uuid = appointment.external_id if appointment.external_id else str(appointment.uuid)
        delete_remote_event(uuid, calendar, subscriber, db, redis, google_client)

        # Mark the slot as cancelled and clear the modification state
        repo.slot.update(
            db,
            slot.id,
            schemas.SlotUpdate(
                booking_status=models.BookingStatus.cancelled,
                booking_tkn=None,
                booking_expires_at=None,
                modified_from_start=None,
            ),
        )

        Tools().send_cancel_vevent(
            background_tasks, appointment, original_slot, subscriber, slot.attendee, schedule_name=schedule_name
        )
        background_tasks.add_task(
            send_modify_decision_email,
            name=slot.attendee.name,
            email=slot.attendee.email,
            date=original_date,
            duration=slot.duration,
            schedule_name=schedule_name,
            confirmed=False,
            to=subscriber.preferred_email,
            lang=subscriber.language,
        )
        return True

    # Otherwise, the booker confirmed the modification
    location_url = schedule.location_url if schedule else appointment.location_url

    # Recreate the booking's Zoom meeting at the new time if it has one
    if appointment.meeting_link_provider == MeetingLinkProviderType.zoom:
        if slot.meeting_link_id:
            try:
                zoom_client = get_zoom_client(subscriber)
                zoom_client.delete_meeting(slot.meeting_link_id)
            except Exception as ex:
                sentry_sdk.capture_exception(ex)
        zoom_url = zoom.create_meeting_link(db, slot, subscriber, appointment.title)
        if zoom_url:
            location_url = zoom_url
        else:
            background_tasks.add_task(
                send_zoom_meeting_failed_email,
                to=subscriber.preferred_email,
                appointment_title=schedule_name,
                lang=subscriber.language,
            )

    # Move the remote event to the new time; save_remote_event re-uses the
    # appointment's uuid/external id, so the event keeps its identity.
    event = schemas.Event(
        title=appointment.title,
        start=slot.start.replace(tzinfo=timezone.utc),
        end=slot.start.replace(tzinfo=timezone.utc) + timedelta(minutes=slot.duration),
        description=schedule.details if schedule else appointment.details or '',
        location=schemas.EventLocation(
            type=models.LocationType.online,
            url=slot.meeting_link_url if slot.meeting_link_url else location_url,
            name=None,
        ),
        uuid=appointment.uuid,
    )

    event = save_remote_event(event, calendar, subscriber, slot, db, redis, google_client)
    if event.external_id:
        repo.appointment.update_external_id(db, appointment, event.external_id)

    # The slot stays booked, now at the new time; clear the modification state
    repo.slot.update(
        db,
        slot.id,
        schemas.SlotUpdate(
            booking_status=models.BookingStatus.booked,
            booking_tkn=None,
            booking_expires_at=None,
            modified_from_start=None,
        ),
    )

    Tools().send_invitation_vevent(
        background_tasks, appointment, slot, subscriber, slot.attendee, schedule_name=schedule_name
    )
    background_tasks.add_task(
        send_modify_decision_email,
        name=slot.attendee.name,
        email=slot.attendee.email,
        date=slot.start.replace(tzinfo=timezone.utc).astimezone(subscriber_tz),
        duration=slot.duration,
        schedule_name=schedule_name,
        confirmed=True,
        to=subscriber.preferred_email,
        lang=subscriber.language,
    )
    return True


@router.put('/public/availability/modify', response_model=schemas.AvailabilitySlotAttendee, tags=['no-cache'])
def decide_on_schedule_availability_modify(
    data: schemas.AvailabilitySlotModify,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    redis=Depends(get_redis),
    google_client: GoogleClient = Depends(get_google_client),
):
    """endpoint for a booker to react to a proposed modification of their booking

    The booker either confirms the new time or cancels the booking, using the
    booking token from the modification email. An undecided modification
    whose token expired is reverted to the original booking instead.
    """
    # get slot and check that a modification is still waiting for a decision
    slot = repo.slot.get(db, data.slot_id)
    if not slot or slot.booking_tkn != data.slot_token or slot.booking_status != BookingStatus.modified:
        raise validation.SlotNotFoundException()

    # An undecided modification whose token expired reverts to the original
    # booking; the remote event was never moved, so nothing else to clean up.
    if slot.booking_expires_at and slot.booking_expires_at < datetime.now():
        repo.slot.revert_modification(db, slot.id)
        raise validation.SlotNotFoundException()

    appointment = slot.appointment
    subscriber = repo.subscriber.get(db, appointment.calendar.owner_id)
    schedule = repo.schedule.get(db, slot.schedule_id) if slot.schedule_id else None

    handle_schedule_availability_modify_decision(
        data.confirmed,
        appointment.calendar,
        schedule,
        subscriber,
        slot,
        db,
        redis,
        google_client,
        background_tasks,
    )

    return schemas.AvailabilitySlotAttendee(
        slot=schemas.SlotBase(start=slot.start, duration=slot.duration),
        attendee=schemas.AttendeeBase(
            email=slot.attendee.email, name=slot.attendee.name, timezone=slot.attendee.timezone
        ),
    )


def handle_schedule_availability_decision(
    confirmed: bool, calendar, schedule, subscriber, slot, db, redis, google_client, background_tasks
):
    """Actual handling of the availability decision
    if confirmed: create an event in remote calendar and send invitation mail
    """

    appointment = None
    appointment_calendar = None
    if slot.appointment:
        # Retrieve the calendar from the appointment not the schedule
        appointment = slot.appointment
        db.add(appointment)
        appointment_calendar = appointment.calendar

    use_google_invite = calendar.provider == CalendarProvider.google and os.getenv('GOOGLE_INVITE_ENABLED') == 'True'

    # TODO: Check booking expiration date
    # check if request was denied
    if confirmed is False:
        # For non-Google calendars, send branded rejection email to the bookee.
        # For Google, the delete with sendUpdates handles the cancellation notification.
        if not use_google_invite:
            Tools().send_reject_vevent(
                background_tasks,
                appointment,
                slot,
                subscriber,
                slot.attendee,
                schedule_name=schedule.name,
            )

        # mark the slot as BookingStatus.declined
        slot_update = schemas.SlotUpdate(booking_status=models.BookingStatus.declined)
        repo.slot.update(db, slot.id, slot_update)

        # Delete remote HOLD event if existing
        if appointment:
            uuid = slot.appointment.external_id if slot.appointment.external_id else str(slot.appointment.uuid)
            send_updates = SendUpdates.ALL if use_google_invite else SendUpdates.NONE
            delete_remote_event(
                uuid, appointment_calendar, subscriber, db, redis, google_client, send_updates=send_updates
            )

        return True

    # otherwise, confirm slot and create event
    location_url = schedule.location_url

    # Rebuild title to remove "HOLD: " if exists
    title = Tools.default_event_title(slot, subscriber)

    if slot.appointment:
        # Update the appointment to closed
        repo.appointment.update_status(db, slot.appointment_id, models.AppointmentStatus.closed)

    # If needed: Create a zoom meeting link for this booking
    if schedule.meeting_link_provider == MeetingLinkProviderType.zoom:
        # In the future we should punt zoom link creation
        # (along with the appointment_id so we can update it after) to a celery task
        zoom_url = zoom.create_meeting_link(db, slot, subscriber, title)
        if zoom_url:
            location_url = zoom_url
        else:
            background_tasks.add_task(
                send_zoom_meeting_failed_email,
                to=subscriber.preferred_email,
                appointment_title=schedule.name,
                lang=subscriber.language,
            )

    event = schemas.Event(
        title=title,
        start=slot.start.replace(tzinfo=timezone.utc),
        end=slot.start.replace(tzinfo=timezone.utc) + timedelta(minutes=slot.duration),
        description=schedule.details or '',
        location=schemas.EventLocation(
            type=models.LocationType.online,
            url=slot.meeting_link_url if slot.meeting_link_url else location_url,
            name=None,
        ),
        uuid=slot.appointment.uuid if slot.appointment else None,
    )

    # Update HOLD event
    appointment = repo.appointment.update_title(db, slot.appointment_id, title)

    if use_google_invite:
        if appointment and appointment.external_id:
            # Patch the tentative hold event to confirmed; Google notifies the bookee.
            con, _ = get_remote_connection(appointment_calendar, subscriber, db, redis, google_client)
            owner_language = subscriber.language if subscriber.language is not None else FALLBACK_LOCALE
            con.confirm_event(appointment.external_id, event=event, organizer_language=owner_language)
        else:
            # No hold event exists (booking_confirmation was false); create a confirmed event directly.
            event = save_remote_event(
                event,
                appointment_calendar,
                subscriber,
                slot,
                db,
                redis,
                google_client,
                send_google_notification=True,
                booking_confirmation=False,
            )
            if appointment and event.external_id:
                repo.appointment.update_external_id(db, appointment, event.external_id)
    else:
        event = save_remote_event(
            event,
            appointment_calendar,
            subscriber,
            slot,
            db,
            redis,
            google_client,
        )
        if appointment and event.external_id:
            repo.appointment.update_external_id(db, appointment, event.external_id)

    # Book the slot at the end
    slot = repo.slot.book(db, slot.id)

    if not use_google_invite:
        Tools().send_invitation_vevent(
            background_tasks,
            appointment,
            slot,
            subscriber,
            slot.attendee,
            schedule_name=schedule.name,
        )

    return True


def get_remote_connection(calendar, subscriber, db, redis, google_client):
    """Retrieves the connector for the given calendar
    Returns connector and organizer email address as tuple
    """
    organizer_email = subscriber.email

    if calendar.provider == CalendarProvider.google:
        external_connection: ExternalConnection | None = calendar.external_connection

        if external_connection is None or external_connection.token is None:
            raise RemoteCalendarConnectionError()

        # Email is stored in the name
        organizer_email = external_connection.name

        con = GoogleConnector(
            db=db,
            redis_instance=redis,
            google_client=google_client,
            remote_calendar_id=calendar.user,
            subscriber_id=subscriber.id,
            calendar_id=calendar.id,
            google_tkn=external_connection.token,
        )
    else:
        con = CalDavConnector(
            db=db,
            redis_instance=redis,
            subscriber_id=subscriber.id,
            calendar_id=calendar.id,
            url=calendar.url,
            user=calendar.user,
            password=calendar.password,
        )

    return (con, organizer_email)


def save_remote_event(
    event,
    calendar,
    subscriber,
    slot,
    db,
    redis,
    google_client,
    send_google_notification=False,
    booking_confirmation=False,
):
    """Create or update a remote event"""
    con, organizer_email = get_remote_connection(calendar, subscriber, db, redis, google_client)

    try:
        return con.save_event(
            event=event,
            attendee=slot.attendee,
            organizer=subscriber,
            organizer_email=organizer_email,
            send_google_notification=send_google_notification,
            booking_confirmation=booking_confirmation,
        )
    except EventNotCreatedException:
        raise EventCouldNotBeAccepted


def delete_remote_event(
    uid: str, calendar, subscriber, db, redis, google_client, send_updates: SendUpdates = SendUpdates.NONE
):
    """Delete a remote event from the connected calendar."""
    con, _ = get_remote_connection(calendar, subscriber, db, redis, google_client)

    try:
        con.delete_event(uid=uid, send_updates=send_updates)
    except EventNotDeletedException:
        raise EventCouldNotBeDeleted
