"""Decide-endpoint behaviour for expired booking holds.

A decision made before the hold's decision window lapses behaves
exactly as before; a decision attempted after the window — whether or
not the expiry consumer has already transitioned the slot — is refused
with 410 SLOT_EXPIRED.
"""

from datetime import datetime, timedelta, time, UTC
from unittest.mock import Mock

from defines import TEST_USER_ID, auth_headers

from appointment.database import models, repo, schemas
from appointment.dependencies import database
from appointment.exceptions import validation
from appointment.controller.auth import signed_url_by_subscriber


class TestDecideExpiredHold:
    start_date = datetime.now() - timedelta(days=4)
    start_date = start_date.date()
    start_time = time(9, tzinfo=UTC)
    end_time = time(10, tzinfo=UTC)

    def _setup_hold(
        self,
        with_db,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
        booking_expires_at,
    ):
        with with_db() as db:
            subscriber = repo.subscriber.get(db, TEST_USER_ID)
        calendar = make_caldav_calendar(subscriber.id, connected=True)
        schedule = make_schedule(
            calendar_id=calendar.id,
            active=True,
            start_date=self.start_date,
            start_time=self.start_time,
            end_time=self.end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
        )
        signed_url = signed_url_by_subscriber(subscriber)

        attendee = make_attendee()
        appointment = make_appointment(calendar.id, status=models.AppointmentStatus.draft, slots=[])
        slot = make_appointment_slot(
            appointment_id=appointment.id,
            attendee_id=attendee.id,
            booking_status=models.BookingStatus.requested,
            booking_tkn='abcd',
            booking_expires_at=booking_expires_at,
        )[0]

        with with_db() as db:
            db.add(slot)
            db.add(appointment)
            slot.schedule_id = schedule.id
            db.commit()
            slot_id = slot.id

        payload = schemas.AvailabilitySlotConfirmation(
            slot_id=slot_id, slot_token='abcd', owner_url=signed_url, confirmed=True
        ).model_dump()
        return slot_id, payload

    def test_decide_after_consumer_expiry_returns_410(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        slot_id, payload = self._setup_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        # The expiry consumer transitions the slot (and clears the token)
        with with_db() as db:
            assert repo.slot.expire(db, slot_id) is not None

        response = with_client.put('/schedule/public/availability/booking', json=payload, headers=auth_headers)
        assert response.status_code == 410, response.text
        assert response.json()['detail']['id'] == validation.SlotExpiredException.id_code

        with with_db() as db:
            assert repo.slot.get(db, slot_id).booking_status == models.BookingStatus.expired

    def test_decide_after_window_lapsed_returns_410(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        slot_id, payload = self._setup_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() - timedelta(minutes=5),
        )

        response = with_client.put('/schedule/public/availability/booking', json=payload, headers=auth_headers)
        assert response.status_code == 410, response.text
        assert response.json()['detail']['id'] == validation.SlotExpiredException.id_code

        # The endpoint refuses but does not consume; the slot stays
        # requested for the expiry consumer to clean up.
        with with_db() as db:
            assert repo.slot.get(db, slot_id).booking_status == models.BookingStatus.requested

    def test_decide_before_expiry_still_confirms(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        slot_id, payload = self._setup_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() + timedelta(days=1),
        )

        response = with_client.put('/schedule/public/availability/booking', json=payload, headers=auth_headers)
        assert response.status_code == 200, response.text

        with with_db() as db:
            assert repo.slot.get(db, slot_id).booking_status == models.BookingStatus.booked

    def test_decide_before_expiry_still_denies(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        slot_id, payload = self._setup_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() + timedelta(days=1),
        )
        payload['confirmed'] = False

        response = with_client.put('/schedule/public/availability/booking', json=payload, headers=auth_headers)
        assert response.status_code == 200, response.text

        with with_db() as db:
            assert repo.slot.get(db, slot_id).booking_status == models.BookingStatus.declined

    def test_decide_while_slot_lock_is_held_returns_410(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        slot_id, payload = self._setup_hold(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            booking_expires_at=datetime.now() + timedelta(days=1),
        )

        # Simulate the expiry consumer holding this slot's lock (its
        # SET NX fails for the endpoint) while a decision comes in.
        held_redis = Mock()
        held_redis.set.return_value = False
        with_client.app.dependency_overrides[database.get_redis] = lambda: held_redis
        try:
            response = with_client.put('/schedule/public/availability/booking', json=payload, headers=auth_headers)
        finally:
            with_client.app.dependency_overrides[database.get_redis] = lambda: None

        assert response.status_code == 410, response.text
        assert response.json()['detail']['id'] == validation.SlotExpiredException.id_code

        # The decision did not go through; the slot stays requested.
        with with_db() as db:
            assert repo.slot.get(db, slot_id).booking_status == models.BookingStatus.requested
