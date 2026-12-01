import json
import logging
import math
import os
import secrets
import requests.exceptions
import sentry_sdk
from redis import Redis, RedisCluster

# database
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse

from .. import utils
from ..database import repo, schemas, models

# authentication
from ..controller.calendar import CalDavConnector, Tools, GoogleConnector
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Request, Response, Query
from ..controller.apis.google_client import GoogleClient
from ..controller.auth import signed_url_by_subscriber, schedule_slugs_by_subscriber, user_links_by_subscriber
from ..database.models import Subscriber, CalendarProvider, MeetingLinkProviderType
from ..database.schemas import ExternalConnection
from ..defines import DATEFMT, DEFAULT_CALENDAR_COLOUR, FALLBACK_LOCALE
from ..dependencies.google import get_google_client
from ..dependencies.zoom import get_zoom_client
from ..dependencies.auth import get_subscriber
from ..dependencies.database import get_db, get_redis
from ..exceptions import validation
from ..exceptions.calendar import EventNotDeletedException
from ..exceptions.validation import RemoteCalendarConnectionError, EventCouldNotBeDeleted
from ..l10n import l10n
from ..tasks.emails import send_modify_email
from .schedule import get_remote_connection, is_this_a_valid_booking_time

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

router = APIRouter()


def is_slots_own_event(event, slot) -> bool:
    """Check whether a remote event is the given slot's own booking.

    While a modification is undecided the booking's remote event still sits
    at the slot's original time, so it must not count as a collision when
    checking the proposed new time.
    """
    try:
        start = event.start
        end = event.end
        if start.tzinfo is not None:
            start = start.astimezone(timezone.utc).replace(tzinfo=None)
        if end.tzinfo is not None:
            end = end.astimezone(timezone.utc).replace(tzinfo=None)
    except AttributeError:
        return False

    return start == slot.start and end == slot.start + timedelta(minutes=slot.duration)


@router.get('/')
def health(db: Session = Depends(get_db)):
    """Small route with no processing that will be used for health checks"""
    try:
        db.query(Subscriber).first()
    except Exception as ex:
        sentry_sdk.capture_exception(ex)
        return JSONResponse(content=l10n('health-bad'), status_code=503)

    if os.getenv('REDIS_URL'):
        try:
            redis_instance: Redis | RedisCluster | None = get_redis()
            if not redis_instance:
                raise RuntimeError('Redis is not available despite being configured. Check settings!')
            redis_instance.ping()
        except Exception as ex:
            sentry_sdk.capture_exception(ex)
            return JSONResponse(content=l10n('health-bad'), status_code=503)

    return JSONResponse(l10n('health-ok'), status_code=200)


@router.get('/session-info')
def session_info():
    """We can put any first-time page load information in here.
    But for now we just need it to ensure that the end-user has a cookie."""
    return True


@router.put('/me', response_model=schemas.SubscriberMeOut)
def update_me(
    data: schemas.SubscriberIn, db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber)
):
    """endpoint to update data of authenticated subscriber"""
    if subscriber.username != data.username and repo.subscriber.get_by_username(db, data.username):
        raise HTTPException(status_code=403, detail=l10n('username-not-available'))

    me = repo.subscriber.update(db=db, data=data, subscriber_id=subscriber.id)
    return schemas.SubscriberMeOut(
        id=me.id,
        username=me.username,
        email=me.email.lower(),
        preferred_email=me.preferred_email,
        name=me.name,
        level=me.level,
        timezone=me.timezone,
        is_setup=me.is_setup,
        avatar_url=me.avatar_url,
        user_link=user_links_by_subscriber(subscriber)[0],
        schedule_slugs=schedule_slugs_by_subscriber(db, subscriber),
        unique_hash=me.unique_hash,
        language=me.language,
        colour_scheme=me.colour_scheme,
        start_of_week=me.start_of_week,
    )


@router.get('/me/calendars', response_model=list[schemas.CalendarOut])
def read_my_calendars(
    db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber), only_connected: bool = True
):
    """get all calendar connections of authenticated subscriber"""
    calendars = repo.calendar.get_by_subscriber(db, subscriber_id=subscriber.id, include_unconnected=not only_connected)
    return [
        schemas.CalendarOut(
            id=c.id,
            external_connection_id=c.external_connection_id,
            title=c.title,
            color=c.color,
            connected=c.connected,
            provider=c.provider,
            url=c.url,
            user=c.user,
        )
        for c in calendars
    ]


@router.get('/me/appointments', response_model=schemas.ListResponse, tags=['no-cache'])
def read_my_appointments(
    page: int = 1,
    per_page: int = 50,
    status: list[str] = Query(
        default=[],
        description='Filter appointments by booking status (requested, booked, declined, cancelled, modified)',
    ),
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
):
    """get appointments of authenticated subscriber"""
    page = max(1, page)  # Ensure page is at least 1
    per_page = max(1, min(per_page, 100))  # Ensure per_page is between 1 and 100

    # Convert filter strings to BookingStatus enum values
    status_filters = []
    for filter_str in status:
        try:
            status_filters.append(models.BookingStatus[filter_str])
        except KeyError:
            # Skip invalid filter values
            continue

    total_count = repo.appointment.count_by_subscriber(
        db, subscriber_id=subscriber.id, status_filters=status_filters if status_filters else None
    )
    appointments = repo.appointment.get_by_subscriber(
        db,
        subscriber_id=subscriber.id,
        page=page - 1,
        per_page=per_page,
        status_filters=status_filters if status_filters else None,
    )

    # Mix in calendar title and color.
    # Note because we `__dict__` any relationship values won't be carried over, so don't forget to manually add those!
    appointments_with_calendar = [
        schemas.AppointmentWithCalendarOut(
            **appointment.__dict__,
            calendar_title=appointment.calendar.title,
            calendar_color=appointment.calendar.color or DEFAULT_CALENDAR_COLOUR,
        )
        for appointment in appointments
    ]

    return schemas.ListResponse(
        items=appointments_with_calendar,
        page_meta=schemas.Paginator(
            page=page,
            per_page=per_page,
            count=len(appointments_with_calendar),
            total_pages=math.ceil(total_count / per_page),
        ),
    )


@router.get('/me/appointments_count_by_status')
def get_appointments_count_by_status(
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
    status: list[str] = Query(
        default=[],
        description='Filter appointments by booking status (requested, booked, declined, cancelled, modified)',
    ),
):
    """get count of appointments by status"""

    # Convert filter strings to BookingStatus enum values
    status_filters = []
    for filter_str in status:
        try:
            status_filters.append(models.BookingStatus[filter_str])
        except KeyError:
            # Skip invalid filter values
            continue

    return {
        'count': repo.appointment.count_by_subscriber(db, subscriber_id=subscriber.id, status_filters=status_filters)
    }


@router.get('/me/signature')
def get_my_signature(subscriber: Subscriber = Depends(get_subscriber)):
    """Retrieve a subscriber's signed short link"""
    return {'url': signed_url_by_subscriber(subscriber)}


@router.post('/me/signature')
def refresh_signature(db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber)):
    """Refresh a subscriber's signed short link"""
    repo.subscriber.update(
        db,
        schemas.SubscriberAuth(
            email=subscriber.email, username=subscriber.username, short_link_hash=secrets.token_hex(32)
        ),
        subscriber.id,
    )

    # Update schedule slugs as well!
    # This is temp until we figure this flow out
    schedules = repo.schedule.get_by_subscriber(db, subscriber.id)
    for schedule in schedules:
        # Clear so we can generate a new one
        schedule.slug = None
        slug = repo.schedule.generate_slug(db, schedule.id)
        if not slug:
            logging.warning('Could not generate unique slug!')

    return True


@router.get('/cal/{id}', response_model=schemas.CalendarConnectionOut)
def read_my_calendar(id: int, db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber)):
    """endpoint to get a calendar from db"""
    cal = repo.calendar.get(db, calendar_id=id)

    if cal is None:
        raise validation.CalendarNotFoundException()
    if not repo.calendar.is_owned(db, calendar_id=id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()

    return schemas.CalendarConnectionOut(
        id=cal.id,
        title=cal.title,
        color=cal.color,
        provider=cal.provider,
        url=cal.url,
        user=cal.user,
        connected=cal.connected,
    )


@router.put('/cal/{id}', response_model=schemas.CalendarOut)
def update_my_calendar(
    id: int,
    calendar: schemas.CalendarConnection,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
):
    """endpoint to update an existing calendar connection for authenticated subscriber"""
    if not repo.calendar.exists(db, calendar_id=id):
        raise validation.CalendarNotFoundException()
    if not repo.calendar.is_owned(db, calendar_id=id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()

    cal = repo.calendar.update(db=db, calendar=calendar, calendar_id=id)
    return schemas.CalendarOut(id=cal.id, title=cal.title, color=cal.color, connected=cal.connected)


@router.post('/cal/{id}/connect', response_model=schemas.CalendarOut)
@router.post('/cal/{id}/disconnect', response_model=schemas.CalendarOut)
def change_my_calendar_connection(
    request: Request,
    id: int,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
):
    """endpoint to update an existing calendar connection for authenticated subscriber
    note this function handles both disconnect and connect (the double route is not a typo.)"""
    if not repo.calendar.exists(db, calendar_id=id):
        raise validation.CalendarNotFoundException()
    if not repo.calendar.is_owned(db, calendar_id=id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()

    # If our path ends with /connect then connect the calendar, otherwise disconnect the calendar
    connect = request.scope.get('path', '').endswith('/connect')

    try:
        cal = repo.calendar.update_connection(db=db, calendar_id=id, is_connected=connect)
    except HTTPException as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)
    return schemas.CalendarOut(id=cal.id, title=cal.title, color=cal.color, connected=cal.connected)


@router.delete('/cal/{id}', response_model=schemas.CalendarOut)
def delete_my_calendar(id: int, db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber)):
    """endpoint to remove a calendar from db"""
    if not repo.calendar.exists(db, calendar_id=id):
        raise validation.CalendarNotFoundException()
    if not repo.calendar.is_owned(db, calendar_id=id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()

    cal = repo.calendar.delete(db=db, calendar_id=id)
    return schemas.CalendarOut(id=cal.id, title=cal.title, color=cal.color, connected=cal.connected)


@router.post('/rmt/calendars', response_model=list[schemas.CalendarConnectionOut], deprecated=True)
def read_remote_calendars(
    connection: schemas.CalendarConnection,
    google_client: GoogleClient = Depends(get_google_client),
    subscriber: Subscriber = Depends(get_subscriber),
    db: Session = Depends(get_db),
):
    """endpoint to get calendars from a remote CalDAV server"""
    if connection.provider == CalendarProvider.google:
        external_connection = utils.list_first(
            repo.external_connection.get_by_type(db, subscriber.id, schemas.ExternalConnectionType.google)
        )

        if external_connection is None or external_connection.token is None:
            raise RemoteCalendarConnectionError()

        con = GoogleConnector(
            db=None,
            redis_instance=None,
            google_client=google_client,
            remote_calendar_id=connection.user,
            subscriber_id=subscriber.id,
            calendar_id=None,
            google_tkn=external_connection.token,
        )
    else:
        con = CalDavConnector(
            db=None,
            redis_instance=None,
            url=connection.url,
            user=connection.user,
            password=connection.password,
            subscriber_id=subscriber.id,
            calendar_id=None,
        )

    try:
        calendars = con.list_calendars()
    except requests.exceptions.RequestException:
        raise RemoteCalendarConnectionError()

    return calendars


@router.post('/rmt/sync')
def sync_remote_calendars(
    db: Session = Depends(get_db),
    redis=Depends(get_redis),
    google_client: GoogleClient = Depends(get_google_client),
    subscriber: Subscriber = Depends(get_subscriber),
):
    """endpoint to sync calendars from a remote server"""
    # Create a list of connections and loop through them with sync
    google_ecs = repo.external_connection.get_by_type(db, subscriber.id, schemas.ExternalConnectionType.google)
    caldav_ecs = repo.external_connection.get_by_type(db, subscriber.id, schemas.ExternalConnectionType.caldav)

    # Filter out any nulls
    ecs = list(filter(lambda ec: ec, [*google_ecs, *caldav_ecs]))

    if len(ecs) == 0:
        raise RemoteCalendarConnectionError()

    for ec in ecs:
        if ec.type == schemas.ExternalConnectionType.google:
            connection = GoogleConnector(
                db=db,
                redis_instance=redis,
                google_client=google_client,
                remote_calendar_id=None,
                calendar_id=None,
                subscriber_id=subscriber.id,
                google_tkn=ec.token,
            )
        else:
            url, username = json.loads(ec.type_id)
            connection = CalDavConnector(
                db=db,
                subscriber_id=subscriber.id,
                redis_instance=redis,
                url=url,
                user=username,
                password=ec.token,
                calendar_id=None,
            )

        error_occurred = connection.sync_calendars()
        # And then redirect back to frontend
        if error_occurred:
            raise HTTPException(500, l10n('calendar-sync-fail'))
    return True


@router.get('/rmt/cal/{id}/{start}/{end}', response_model=list[schemas.Event], tags=['no-cache'])
def read_remote_events(
    id: int,
    start: str,
    end: str,
    force_refresh: bool = False,
    db: Session = Depends(get_db),
    google_client: GoogleClient = Depends(get_google_client),
    subscriber: Subscriber = Depends(get_subscriber),
    redis_instance: Redis | RedisCluster | None = Depends(get_redis),
):
    """endpoint to get events in a given date range from a remote calendar"""
    if not repo.calendar.is_owned(db, calendar_id=id, subscriber_id=subscriber.id):
        raise validation.CalendarNotAuthorizedException()

    db_calendar = repo.calendar.get(db, calendar_id=id)
    if db_calendar is None:
        raise validation.CalendarNotFoundException()

    if db_calendar.provider == CalendarProvider.google:
        external_connection = db_calendar.external_connection

        if external_connection is None or external_connection.token is None:
            raise RemoteCalendarConnectionError()

        con = GoogleConnector(
            db=db,
            redis_instance=redis_instance,
            google_client=google_client,
            remote_calendar_id=db_calendar.user,
            calendar_id=db_calendar.id,
            subscriber_id=subscriber.id,
            google_tkn=external_connection.token,
        )
    else:
        con = CalDavConnector(
            db=db,
            redis_instance=redis_instance,
            url=db_calendar.url,
            user=db_calendar.user,
            password=db_calendar.password,
            subscriber_id=subscriber.id,
            calendar_id=db_calendar.id,
        )

    # Bust the cache if refresh is requested
    if force_refresh:
        con.bust_cached_events()

    try:
        events = con.list_events(start, end)
    except requests.exceptions.RequestException:
        raise RemoteCalendarConnectionError()

    for e in events:
        e.calendar_title = db_calendar.title
        e.calendar_color = db_calendar.color
    return events


@router.get('/apmt/serve/ics/{slug}/{slot_id}')
def public_appointment_serve_ics(slug: str, slot_id: int, db: Session = Depends(get_db)):
    """endpoint to serve ICS file for time slot to download"""
    db_appointment = repo.appointment.get_public(db, slug=slug)
    if db_appointment is None:
        raise validation.AppointmentNotFoundException()

    if not repo.appointment.has_slot(db, appointment_id=db_appointment.id, slot_id=slot_id):
        raise validation.SlotNotFoundException()

    slot = repo.slot.get(db=db, slot_id=slot_id)
    if slot is None:
        raise validation.SlotNotFoundException()

    organizer = repo.subscriber.get_by_appointment(db=db, appointment_id=db_appointment.id)

    ics_text = Tools().create_vevent(appointment=db_appointment, slot=slot, organizer=organizer).decode('utf-8')

    return Response(
        content=ics_text,
        media_type='text/calendar; charset=utf-8',
        headers={'Content-Disposition': 'attachment; filename="invite.ics"'},
    )


@router.put('/apmt/{id}/modify', response_model=schemas.Appointment)
def modify_my_appointment(
    id: int,
    appointment_data: schemas.AppointmentModifyRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
    redis=Depends(get_redis),
    google_client: GoogleClient = Depends(get_google_client),
):
    """endpoint to modify an appointment

    Proposes a new title and start time for a booked slot. The change is
    applied to the database right away (slot status becomes `modified`),
    but the remote calendar event is only moved once the booker confirms
    the modification via the link sent to them by email. The booker can
    also cancel the booking instead; if they don't decide within a day,
    the modification expires and the slot reverts to its original time.
    """
    if not repo.appointment.exists(db, appointment_id=id):
        raise validation.AppointmentNotFoundException()
    if not repo.appointment.is_owned(db, appointment_id=id, subscriber_id=subscriber.id):
        raise validation.AppointmentNotAuthorizedException()

    appointment = repo.appointment.get(db, id)
    slot = repo.slot.get(db, appointment_data.slot_id)
    if slot is None or slot.appointment_id != appointment.id:
        raise validation.SlotNotFoundException()

    # Only a booked slot can be modified, and only if there is a booker who
    # can confirm or cancel the proposed modification.
    if slot.booking_status != models.BookingStatus.booked or slot.attendee is None:
        raise validation.SlotNotFoundException()

    schedule = repo.schedule.get(db, schedule_id=slot.schedule_id) if slot.schedule_id else None
    calendar = appointment.calendar

    # Validate the proposed start time before changing anything
    candidate = schemas.SlotBase(start=appointment_data.start, duration=slot.duration)
    if schedule is not None:
        if not is_this_a_valid_booking_time(schedule, candidate):
            raise validation.SlotNotFoundException()
        if repo.slot.exists_on_schedule(db, candidate, schedule.id, exclude_slot_id=slot.id):
            raise validation.SlotAlreadyTakenException()

    # Check the remote calendars for collisions, excluding this booking's own
    # event, which still sits at the original time until the booker confirms.
    con, _ = get_remote_connection(calendar, subscriber, db, redis, google_client)
    con.bust_cached_events(True)
    if schedule is not None:
        calendars = repo.calendar.get_by_subscriber(db, subscriber.id, False)
        existing_events = Tools.existing_events_for_schedule(
            schedule, calendars, subscriber, google_client, db, redis
        )
    else:
        existing_events = con.list_events(
            (appointment_data.start - timedelta(days=1)).strftime(DATEFMT),
            (appointment_data.start + timedelta(days=2)).strftime(DATEFMT),
        )
    existing_events = [event for event in existing_events if not is_slots_own_event(event, slot)]
    collisions = Tools.events_roll_up_difference([candidate], existing_events)
    # If we only have booked entries in this list then it means our slot is not available.
    if all(evt.booking_status == models.BookingStatus.booked for evt in collisions):
        raise validation.SlotAlreadyTakenException()

    attendee = slot.attendee
    old_start = slot.start

    # Preserve the original start time and set a fresh decision token before
    # applying the modification, so an undecided modification can be reverted.
    token = models.random_slug()
    repo.slot.update(
        db,
        slot.id,
        schemas.SlotUpdate(
            modified_from_start=old_start,
            booking_tkn=token,
            booking_expires_at=datetime.now() + timedelta(days=1),
        ),
    )

    modified_appointment = repo.appointment.update_title_and_slot(
        db=db, appointment_id=id, appointment_data=appointment_data
    )

    # Send email to the booker with links to confirm the new time or cancel
    # the booking; appointment_data.notes is the reason for the modification.
    signed_url = signed_url_by_subscriber(subscriber)
    url = f'{signed_url}/modify-confirm/{slot.id}/{token}'

    lang = attendee.language if attendee.language is not None else FALLBACK_LOCALE
    try:
        tz = ZoneInfo(attendee.timezone) if attendee.timezone else timezone.utc
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        tz = timezone.utc

    new_start = appointment_data.start
    if new_start.tzinfo is None:
        new_start = new_start.replace(tzinfo=timezone.utc)

    background_tasks.add_task(
        send_modify_email,
        confirm_url=f'{url}/1',
        cancel_url=f'{url}/0',
        owner_name=subscriber.name,
        owner_email=subscriber.email,
        schedule_name=schedule.name if schedule else appointment.title,
        old_date=old_start.replace(tzinfo=timezone.utc).astimezone(tz),
        date=new_start.astimezone(tz),
        duration=slot.duration,
        notes=appointment_data.notes,
        to=attendee.email,
        lang=lang,
    )

    return modified_appointment


@router.delete('/apmt/{id}')
def delete_my_appointment(id: int, db: Session = Depends(get_db), subscriber: Subscriber = Depends(get_subscriber)):
    """endpoint to remove a appointment from db"""
    if not repo.appointment.exists(db, appointment_id=id):
        raise validation.AppointmentNotFoundException()
    if not repo.appointment.is_owned(db, appointment_id=id, subscriber_id=subscriber.id):
        raise validation.AppointmentNotAuthorizedException()

    repo.appointment.delete(db=db, appointment_id=id)
    return True


@router.post('/apmt/{id}/cancel')
def cancel_my_appointment(
    id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    subscriber: Subscriber = Depends(get_subscriber),
    redis=Depends(get_redis),
    google_client=Depends(get_google_client),
):
    """endpoint to cancel an appointment from db"""
    if not repo.appointment.exists(db, appointment_id=id):
        raise validation.AppointmentNotFoundException()
    if not repo.appointment.is_owned(db, appointment_id=id, subscriber_id=subscriber.id):
        raise validation.AppointmentNotAuthorizedException()

    appointment = repo.appointment.get(db, id)
    zoom_client = None
    remote_calendar_connection = None

    # If needed, get a hold of the Zoom client
    if appointment.meeting_link_provider == MeetingLinkProviderType.zoom:
        try:
            zoom_client = get_zoom_client(subscriber)
        except Exception as ex:
            sentry_sdk.capture_exception(ex)

    # Get remote calendar connection
    if appointment.calendar.provider == CalendarProvider.google:
        external_connection: ExternalConnection | None = appointment.calendar.external_connection

        if external_connection is None or external_connection.token is None:
            raise RemoteCalendarConnectionError()

        remote_calendar_connection = GoogleConnector(
            db=db,
            redis_instance=redis,
            google_client=google_client,
            remote_calendar_id=appointment.calendar.user,
            subscriber_id=subscriber.id,
            calendar_id=appointment.calendar.id,
            google_tkn=external_connection.token,
        )
    else:
        remote_calendar_connection = CalDavConnector(
            db=db,
            redis_instance=redis,
            subscriber_id=subscriber.id,
            calendar_id=appointment.calendar.id,
            url=appointment.calendar.url,
            user=appointment.calendar.user,
            password=appointment.calendar.password,
        )

    # Send cancel information to all slots' bookees
    for slot in appointment.slots:
        schedule = repo.schedule.get(db, schedule_id=slot.schedule_id)
        schedule_name = schedule.name if schedule else appointment.title
        Tools().send_cancel_vevent(
            background_tasks,
            appointment,
            slot,
            subscriber,
            slot.attendee,
            schedule_name=schedule_name,
        )

        # If needed, delete appointment's Zoom meeting through Zoom client
        if zoom_client:
            try:
                zoom_client.delete_meeting(slot.meeting_link_id)
            except Exception as ex:
                sentry_sdk.capture_exception(ex)

        # Mark the slot as BookingStatus.cancelled
        slot_update = schemas.SlotUpdate(booking_status=models.BookingStatus.cancelled)
        repo.slot.update(db, slot.id, slot_update)

    # Delete the remote calendar event
    uuid = appointment.external_id if appointment.external_id else str(appointment.uuid)

    try:
        remote_calendar_connection.delete_event(uid=uuid)
    except EventNotDeletedException:
        raise EventCouldNotBeDeleted
