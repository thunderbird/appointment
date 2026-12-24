import zoneinfo
from datetime import date, time, datetime, timedelta, timezone, UTC
from unittest.mock import patch, Mock

import pytest
from fastapi import Request
from freezegun import freeze_time

from appointment import defines
from appointment.tasks import emails as email_tasks
from appointment.controller.auth import signed_url_by_subscriber
from appointment.controller.calendar import CalDavConnector
from appointment.database import schemas, models, repo
from appointment.exceptions import validation
from appointment.exceptions.validation import EventCouldNotBeDeleted
from appointment.dependencies import auth
from defines import DAY1, DAY5, DAY14, DAY2, TEST_USER_ID, auth_headers


class TestSchedule:
    @pytest.fixture
    def schedule_input(self):
        """Sample schedule input data excluding the calendar id (add that in yourself!)"""
        return {
            'name': 'Schedule',
            'location_type': 2,
            'location_url': 'https://test.org',
            'details': 'Lorem Ipsum',
            'start_date': DAY1,
            'end_date': DAY14,
            'start_time': '10:00',
            'end_time': '18:00',
            'earliest_booking': 1440,
            'farthest_booking': 20160,
            'weekdays': [1, 2, 3, 4, 5],
            'slot_duration': 30,
            'timezone': 'America/Vancouver',
        }

    def test_create_schedule_on_connected_calendar(self, with_client, make_caldav_calendar, schedule_input):
        generated_calendar = make_caldav_calendar(connected=True)

        response = with_client.post(
            '/schedule',
            json={'calendar_id': generated_calendar.id, **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['time_created'] is not None
        assert data['time_updated'] is not None
        assert data['calendar_id'] == generated_calendar.id
        assert data['name'] == 'Schedule'
        assert data['location_type'] == 2
        assert data['location_url'] == 'https://test.org'
        assert data['details'] == 'Lorem Ipsum'
        assert data['start_date'] == DAY1
        assert data['end_date'] == DAY14
        assert data['start_time'] == '10:00'
        assert data['end_time'] == '18:00'
        assert data['earliest_booking'] == 1440
        assert data['farthest_booking'] == 20160
        assert data['weekdays'] is not None
        weekdays = data['weekdays']
        assert len(weekdays) == 5
        assert weekdays == [1, 2, 3, 4, 5]
        assert data['slot_duration'] == 30
        assert data['slug'] is None

    def test_create_schedule_with_custom_slug(self, with_client, make_caldav_calendar, schedule_input):
        generated_calendar = make_caldav_calendar(connected=True)

        response = with_client.post(
            '/schedule',
            json={'calendar_id': generated_calendar.id, 'slug': 'my-custom-slug', **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['slug'] == 'my-custom-slug'

    def test_create_schedule_with_end_time_before_start_time(
        self, with_client, make_caldav_calendar, make_schedule, schedule_input
    ):
        generated_calendar = make_caldav_calendar(connected=True)

        schedule_data = schedule_input
        # start_time and end_time are always in UTC
        # 9am and 8am PT
        schedule_data['start_time'] = '17:00'
        schedule_data['end_time'] = '16:00'

        response = with_client.post(
            '/schedule',
            json={'calendar_id': generated_calendar.id, **schedule_data},
            headers=auth_headers,
        )
        assert response.status_code == 422, response.text
        data = response.json()

        assert 'detail' in data
        assert len(data.get('detail')) == 1
        # Should be at least start_time + slot_duration
        # The frontend will format this because of locale and timezone concerns
        assert data.get('detail')[0]['type'] == defines.END_TIME_BEFORE_START_TIME_ERR
        assert data.get('detail')[0]['msg'] == '{field} should be at least {value}.'
        assert data.get('detail')[0]['ctx']['err_field'] == 'end_time'
        assert data.get('detail')[0]['ctx']['err_value'] == '17:30:00'

    def test_create_schedule_on_unconnected_calendar(
        self, with_client, make_caldav_calendar, make_schedule, schedule_input
    ):
        generated_calendar = make_caldav_calendar(connected=False)
        generated_schedule = make_schedule(calendar_id=generated_calendar.id)

        response = with_client.post(
            '/schedule',
            json={'calendar_id': generated_schedule.calendar_id, **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text

    def test_create_schedule_on_missing_calendar(self, with_client, make_schedule, schedule_input):
        generated_schedule = make_schedule()

        response = with_client.post(
            '/schedule',
            json={'calendar_id': generated_schedule.id + 1, **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 404, response.text

    def test_create_schedule_on_foreign_calendar(
        self, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule, schedule_input
    ):
        the_other_guy = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(the_other_guy.id)
        generated_schedule = make_schedule(calendar_id=generated_calendar.id)

        response = with_client.post(
            '/schedule',
            json={
                'calendar_id': generated_schedule.id,
                **schedule_input,
            },
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text

    def test_read_schedules(self, with_client, make_schedule):
        generated_schedule = make_schedule()

        response = with_client.get('/schedule', headers=auth_headers)
        assert response.status_code == 200, response.text
        data = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        data = data[0]
        assert data['time_created'] is not None
        assert data['time_updated'] is not None
        assert data['calendar_id'] == generated_schedule.calendar_id
        assert data['name'] == generated_schedule.name
        assert data['location_type'] == generated_schedule.location_type.value
        assert data['location_url'] == generated_schedule.location_url
        assert data['details'] == generated_schedule.details
        assert data['start_date'] == generated_schedule.start_date.isoformat()
        assert data['end_date'] == generated_schedule.end_date.isoformat()
        assert data['start_time'] == generated_schedule.start_time.isoformat('minutes')
        assert data['end_time'] == generated_schedule.end_time.isoformat('minutes')
        assert data['earliest_booking'] == generated_schedule.earliest_booking
        assert data['farthest_booking'] == generated_schedule.farthest_booking
        assert data['weekdays'] is not None
        weekdays = data['weekdays']
        assert len(weekdays) == len(generated_schedule.weekdays)
        assert weekdays == generated_schedule.weekdays
        assert data['slot_duration'] == generated_schedule.slot_duration

    def test_read_existing_schedule(self, with_client, make_schedule):
        generated_schedule = make_schedule()

        response = with_client.get(f'/schedule/{generated_schedule.id}', headers=auth_headers)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['time_created'] is not None
        assert data['time_updated'] is not None
        assert data['calendar_id'] == generated_schedule.calendar_id
        assert data['name'] == generated_schedule.name
        assert data['location_type'] == generated_schedule.location_type.value
        assert data['location_url'] == generated_schedule.location_url
        assert data['details'] == generated_schedule.details
        assert data['start_date'] == generated_schedule.start_date.isoformat()
        assert data['end_date'] == generated_schedule.end_date.isoformat()
        assert data['start_time'] == generated_schedule.start_time.isoformat('minutes')
        assert data['end_time'] == generated_schedule.end_time.isoformat('minutes')
        assert data['earliest_booking'] == generated_schedule.earliest_booking
        assert data['farthest_booking'] == generated_schedule.farthest_booking
        assert data['weekdays'] is not None
        weekdays = data['weekdays']
        assert len(weekdays) == len(generated_schedule.weekdays)
        assert weekdays == generated_schedule.weekdays
        assert data['slot_duration'] == generated_schedule.slot_duration

    def test_read_missing_schedule(self, with_client, make_schedule):
        generated_schedule = make_schedule()

        response = with_client.get(f'/schedule/{generated_schedule.id + 1}', headers=auth_headers)
        assert response.status_code == 404, response.text

    def test_read_foreign_schedule(self, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule):
        the_other_guy = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(the_other_guy.id)
        generated_schedule = make_schedule(calendar_id=generated_calendar.id)

        response = with_client.get(f'/schedule/{generated_schedule.id}', headers=auth_headers)
        assert response.status_code == 403, response.text

    def test_update_schedule_rejects_duplicate_slug(
        self, with_client, make_caldav_calendar, make_schedule, schedule_input
    ):
        calendar = make_caldav_calendar(connected=True)
        make_schedule(slug='my-booking', calendar_id=calendar.id)
        other_schedule = make_schedule(slug='other-link', calendar_id=calendar.id)

        response = with_client.put(
            f'/schedule/{other_schedule.id}',
            json={
                'calendar_id': other_schedule.calendar_id,
                'slug': 'my-booking',
                **schedule_input,
            },
            headers=auth_headers,
        )

        assert response.status_code == 400, response.text
        data = response.json()
        assert data['detail']['id'] == 'SCHEDULE_SLUG_TAKEN'

    def test_create_schedule_rejects_second_schedule(
        self, with_client, with_db, make_caldav_calendar, make_schedule, schedule_input
    ):
        calendar = make_caldav_calendar(connected=True)
        make_schedule(calendar_id=calendar.id)

        response = with_client.post(
            '/schedule',
            json={'calendar_id': calendar.id, **schedule_input},
            headers=auth_headers,
        )

        assert response.status_code == 400, response.text
        data = response.json()
        assert data['detail']['id'] == 'SCHEDULE_ALREADY_EXISTS'

        with with_db() as db:
            assert len(repo.schedule.get_by_subscriber(db, TEST_USER_ID)) == 1

    def test_update_schedule_allows_slug_used_by_other_owner(
        self,
        with_client,
        with_db,
        make_schedule,
        make_pro_subscriber,
        make_caldav_calendar,
        schedule_input,
    ):
        make_schedule(slug='my-booking')
        other_subscriber = make_pro_subscriber()
        other_calendar = make_caldav_calendar(subscriber_id=other_subscriber.id, connected=True)
        other_schedule = make_schedule(slug='other-link', calendar_id=other_calendar.id)

        def override_other_subscriber(request: Request):
            if 'authorization' not in request.headers:
                raise validation.InvalidTokenException()
            db = with_db()
            return repo.subscriber.get(db, other_subscriber.id)

        original_override = with_client.app.dependency_overrides[auth.get_subscriber]
        with_client.app.dependency_overrides[auth.get_subscriber] = override_other_subscriber

        try:
            response = with_client.put(
                f'/schedule/{other_schedule.id}',
                json={
                    'calendar_id': other_schedule.calendar_id,
                    'slug': 'my-booking',
                    **schedule_input,
                },
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            assert response.json()['slug'] == 'my-booking'
        finally:
            with_client.app.dependency_overrides[auth.get_subscriber] = original_override

    def test_update_schedule_allows_unchanged_slug(self, with_client, make_schedule):
        generated_schedule = make_schedule(slug='my-booking')

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [2, 4, 6],
                'slot_duration': 60,
                'slug': 'my-booking',
            },
            headers=auth_headers,
        )

        assert response.status_code == 200, response.text
        assert response.json()['slug'] == 'my-booking'

    def test_update_existing_schedule(self, with_client, make_schedule):
        generated_schedule = make_schedule()

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [2, 4, 6],
                'slot_duration': 60,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['time_created'] is not None
        assert data['time_updated'] is not None
        assert data['calendar_id'] == generated_schedule.calendar_id
        assert data['name'] == 'Schedulex'
        assert data['location_type'] == 1
        assert data['location_url'] == 'https://testx.org'
        assert data['details'] == 'Lorem Ipsumx'
        assert data['start_date'] == DAY2
        assert data['end_date'] == DAY5
        assert data['start_time'] == '09:00'
        assert data['end_time'] == '17:00'
        assert data['earliest_booking'] == 1000
        assert data['farthest_booking'] == 20000
        assert data['weekdays'] is not None
        weekdays = data['weekdays']
        assert len(weekdays) == 3
        assert weekdays == [2, 4, 6]
        assert data['slot_duration'] == 60

    def test_update_schedule_availabilities(self, with_client, make_schedule):
        generated_schedule = make_schedule(use_custom_availabilities=True)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [2, 4, 6],
                'use_custom_availabilities': True,
                'availabilities': [
                    {
                        'day_of_week': 2,
                        'start_time': '09:00',
                        'end_time': '15:00',
                        'schedule_id': generated_schedule.id,
                    },
                    {
                        'day_of_week': 4,
                        'start_time': '11:00',
                        'end_time': '15:00',
                        'schedule_id': generated_schedule.id,
                    },
                    {
                        'day_of_week': 6,
                        'start_time': '13:00',
                        'end_time': '15:00',
                        'schedule_id': generated_schedule.id,
                    },
                ],
                'slot_duration': 60,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['weekdays'] is not None
        assert len(data['weekdays']) == 3
        assert data['weekdays'] == [2, 4, 6]
        assert data['availabilities'] is not None
        assert len(data['availabilities']) == 3
        assert data['availabilities'][2]['day_of_week'] == 6

    def test_update_multiple_valid_schedule_availabilities_per_weekday(self, with_client, make_schedule):
        generated_schedule = make_schedule(use_custom_availabilities=True)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [4],
                'use_custom_availabilities': True,
                'availabilities': [
                    {
                        'day_of_week': 4,
                        'start_time': '09:00',
                        'end_time': '10:00',
                        'schedule_id': generated_schedule.id,
                    },
                    {
                        'day_of_week': 4,
                        'start_time': '11:00',
                        'end_time': '13:00',
                        'schedule_id': generated_schedule.id,
                    },
                    {
                        'day_of_week': 4,
                        'start_time': '14:00',
                        'end_time': '16:00',
                        'schedule_id': generated_schedule.id,
                    },
                ],
                'slot_duration': 60,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['weekdays'] is not None
        assert len(data['weekdays']) == 1
        assert data['weekdays'] == [4]
        assert data['availabilities'] is not None
        assert len(data['availabilities']) == 3
        assert data['availabilities'][2]['day_of_week'] == 4

    def test_update_multiple_invalid_schedule_availabilities_per_weekday(self, with_client, make_schedule):
        # Test invalid adjacent time slots
        generated_schedule = make_schedule(use_custom_availabilities=True)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [4],
                'use_custom_availabilities': True,
                'availabilities': [
                    {
                        'day_of_week': 4,
                        'start_time': '09:00',
                        'end_time': '10:00',
                        'schedule_id': generated_schedule.id,
                    },
                    {
                        'day_of_week': 4,
                        'start_time': '09:00',
                        'end_time': '11:00',
                        'schedule_id': generated_schedule.id,
                    },
                ],
                'slot_duration': 60,
            },
            headers=auth_headers,
        )
        assert response.status_code == 400, response.text

        # Test invalid start / end times
        generated_schedule = make_schedule(use_custom_availabilities=True)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [4],
                'use_custom_availabilities': True,
                'availabilities': [
                    {
                        'day_of_week': 4,
                        'start_time': '13:00',
                        'end_time': '12:00',
                        'schedule_id': generated_schedule.id,
                    },
                ],
                'slot_duration': 60,
            },
            headers=auth_headers,
        )
        assert response.status_code == 400, response.text

        # Test duration of a slot is to small (won't fit into the configured slot_duration)
        generated_schedule = make_schedule(use_custom_availabilities=True)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': 'Schedulex',
                'location_type': 1,
                'location_url': 'https://testx.org',
                'details': 'Lorem Ipsumx',
                'start_date': DAY2,
                'end_date': DAY5,
                'start_time': '09:00',
                'end_time': '17:00',
                'earliest_booking': 1000,
                'farthest_booking': 20000,
                'weekdays': [4],
                'use_custom_availabilities': True,
                'availabilities': [
                    {
                        'day_of_week': 4,
                        'start_time': '09:00',
                        'end_time': '10:00',
                        'schedule_id': generated_schedule.id,
                    },
                    {
                        'day_of_week': 4,
                        'start_time': '13:00',
                        'end_time': '13:30',
                        'schedule_id': generated_schedule.id,
                    },
                ],
                'slot_duration': 60,
            },
            headers=auth_headers,
        )
        assert response.status_code == 400, response.text

    def test_update_existing_schedule_with_html(self, with_client, make_schedule):
        generated_schedule = make_schedule()

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={
                'calendar_id': generated_schedule.calendar_id,
                'name': '<i>Schedule</i>',
                'details': 'Lorem <p>test</p> Ipsum<br><script>run_evil();</script>',
                'start_time': '09:00',
                'end_time': '17:00',
                'start_date': DAY2,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data['name'] == 'Schedule'
        assert data['details'] == 'Lorem test Ipsum'

    def test_update_missing_schedule(self, with_client, make_schedule, schedule_input):
        generated_schedule = make_schedule()

        response = with_client.put(
            f'/schedule/{generated_schedule.id + 1}',
            json={'calendar_id': generated_schedule.calendar_id, **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 404, response.text

    def test_update_foreign_schedule(
        self, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule, schedule_input
    ):
        the_other_guy = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(the_other_guy.id)
        generated_schedule = make_schedule(calendar_id=generated_calendar.id)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={'calendar_id': generated_schedule.calendar_id, **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text

    def test_update_schedule_onto_foreign_calendar(
        self, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule, schedule_input
    ):
        own_schedule = make_schedule()
        the_other_guy = make_pro_subscriber()
        foreign_calendar = make_caldav_calendar(the_other_guy.id, connected=True)

        response = with_client.put(
            f'/schedule/{own_schedule.id}',
            json={**schedule_input, 'calendar_id': foreign_calendar.id},
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text
        assert response.json()['detail']['id'] == 'CALENDAR_NOT_AUTH'

    def test_update_schedule_unconnected_calendar(
        self, with_client, make_caldav_calendar, make_schedule, schedule_input
    ):
        generated_calendar = make_caldav_calendar(connected=False)
        generated_schedule = make_schedule(calendar_id=generated_calendar.id)

        response = with_client.put(
            f'/schedule/{generated_schedule.id}',
            json={'calendar_id': generated_schedule.calendar_id, **schedule_input},
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text
        data = response.json()
        assert data['detail']['id'] == 'CALENDAR_NOT_CONNECTED'

    def test_public_availability(
        self, monkeypatch, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule
    ):
        class MockCaldavConnector:
            @staticmethod
            def __init__(self, db, redis_instance, url, user, password, subscriber_id, calendar_id):
                """We don't want to initialize a client"""
                pass

            @staticmethod
            def get_busy_time(self, remote_calendar_ids, start, end):
                return []

        monkeypatch.setattr(CalDavConnector, '__init__', MockCaldavConnector.__init__)
        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        start_date = date(2024, 3, 1)
        start_time = time(17, tzinfo=UTC)
        # Next day
        end_time = time(1, tzinfo=UTC)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        signed_url = signed_url_by_subscriber(subscriber)

        # Check availability at the start of the schedule
        with freeze_time(start_date):
            # We create the schedule inside the freeze_time block and set time_updated explicitly,
            # because the DB server_default=func.now() is not frozen by freezegun. start_time_local
            # uses time_updated for UTC->local conversion; a date in early March 2024 (PST) yields 09:00.
            make_schedule(
                calendar_id=generated_calendar.id,
                active=True,
                start_date=start_date,
                start_time=start_time,
                end_time=end_time,
                end_date=None,
                earliest_booking=1440,
                farthest_booking=20160,
                slot_duration=30,
                time_updated=datetime(2024, 3, 1),
            )

            response = with_client.post(
                '/schedule/public/availability',
                json={'url': signed_url},
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            data = response.json()
            slots = data['slots']

            # Based off the earliest_booking our earliest slot is tomorrow at 9:00am
            # 2024-03-04 is before spring-forward (Mar 10), so offset is PST (-08:00)
            assert slots[0]['start'] == '2024-03-04T09:00:00-08:00'
            # 2024-03-15 is after spring-forward, so offset is PDT (-07:00)
            # The schedule ends at 01:00 UTC (= 17:00 local) so the last slot starts at 16:30
            assert slots[-1]['start'] == '2024-03-15T16:30:00-07:00'

        # Check availability over a year from now
        with freeze_time(date(2025, 6, 1)):
            response = with_client.post(
                '/schedule/public/availability',
                json={'url': signed_url},
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            data = response.json()
            slots = data['slots']

            assert slots[0]['start'] == '2025-06-02T09:00:00-07:00'
            assert slots[-1]['start'] == '2025-06-13T16:30:00-07:00'

        # Check availability with a start date day greater than the farthest_booking day
        with freeze_time(date(2025, 6, 27)):
            response = with_client.post(
                '/schedule/public/availability',
                json={'url': signed_url},
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            data = response.json()
            slots = data['slots']

            assert slots[0]['start'] == '2025-06-30T09:00:00-07:00'
            assert slots[-1]['start'] == '2025-07-11T16:30:00-07:00'

    def test_public_availability_with_blockers(
        self, monkeypatch, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule
    ):
        """Test public availability route with blocked off times.
        Ensuring the blocked off time displays as such and is otherwise normal.
        """
        start_date = date(2024, 3, 3)
        end_date = date(2024, 3, 6)

        tz = zoneinfo.ZoneInfo('America/Vancouver')

        # In UTC... 9 - 4 Vancouver time
        schedule_start_time = time(17, tzinfo=UTC)
        schedule_end_time = time(0, tzinfo=UTC)

        # Test times are asserted against events created by blocker times.
        # Follows the format:
        # { (start_datetime, end_datetime): can we book? }
        testing_times = {
            # 10:00 - 11:00 = Blocked
            (datetime(2024, 3, 4, 10, tzinfo=tz), datetime(2024, 3, 4, 11, tzinfo=tz)): False,
            # 12:00 - 14:00 = Bookable!
            (datetime(2024, 3, 4, 12, tzinfo=tz), datetime(2024, 3, 4, 14, tzinfo=tz)): True,
            # 15:00 - 16:00 = Blocked
            (datetime(2024, 3, 4, 15, tzinfo=tz), datetime(2024, 3, 4, 16, tzinfo=tz)): False,
        }

        # Note: These must be timezoned
        blocker_times = [
            # Blocker 10:00 - 11:00
            (datetime(2024, 3, 4, 10, tzinfo=tz), datetime(2024, 3, 4, 11, tzinfo=tz)),
            # Blocker 15:30 - 16:00
            (datetime(2024, 3, 4, 15, 30, tzinfo=tz), datetime(2024, 3, 4, 16, tzinfo=tz)),
        ]

        class MockCaldavConnector:
            @staticmethod
            def __init__(self, db, redis_instance, url, user, password, subscriber_id, calendar_id):
                """We don't want to initialize a client"""
                pass

            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return [
                    {'start': start_end_datetimes[0], 'end': start_end_datetimes[1]}
                    for start_end_datetimes in blocker_times
                ]

        monkeypatch.setattr(CalDavConnector, '__init__', MockCaldavConnector.__init__)
        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=schedule_start_time,
            end_time=schedule_end_time,
            end_date=end_date,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
        )

        signed_url = signed_url_by_subscriber(subscriber)

        with freeze_time(start_date):
            # Check availability at the start of the schedule
            response = with_client.post(
                '/schedule/public/availability',
                json={'url': signed_url},
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            data = response.json()
            slots = data['slots']

            # Remap slots into dict with start time as key
            start_dates = map(lambda s: s['start'], slots)
            slots_dict = dict(zip(start_dates, slots))

            for test_time, expected_assert in testing_times.items():
                # Format our test time as an iso date string
                iso = test_time[0].isoformat()
                assert iso in slots_dict

                slot = slots_dict[iso]
                assert (
                    slot['booking_status'] == models.BookingStatus.none.value
                    if expected_assert
                    else models.BookingStatus.booked.value
                )

    def test_public_availability_sched_not_active(self, with_client, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        signed_url = signed_url_by_subscriber(subscriber)

        # Check availability at the start of the schedule
        response = with_client.post(
            '/schedule/public/availability',
            json={'url': signed_url},
            headers=auth_headers,
        )
        assert response.status_code == 404, response.text
        data = response.json()
        assert data['detail']['id'] == 'SCHEDULE_NOT_ACTIVE'

    @pytest.mark.parametrize('method,path', [('post', ''), ('put', '/request')])
    def test_public_booking_is_offline_for_a_subscriber_who_lost_access(
        self, with_db, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule, method, path
    ):
        """An active schedule can't be viewed or booked while its owner isn't entitled to use the service."""
        subscriber = make_pro_subscriber()
        calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(calendar_id=calendar.id, active=True)
        signed_url = signed_url_by_subscriber(subscriber)

        with with_db() as db:
            repo.subscriber.mark_access_lost(db, repo.subscriber.get(db, subscriber.id))

        response = getattr(with_client, method)(
            f'/schedule/public/availability{path}',
            json={'url': signed_url},
            headers=auth_headers,
        )
        assert response.status_code == 404, response.text
        assert response.json()['detail']['id'] == 'SCHEDULE_NOT_ACTIVE'

    def test_public_availability_remote_calendar_connection_error(
        self, monkeypatch, with_client, make_pro_subscriber, make_caldav_calendar, make_schedule
    ):
        """Test that a RemoteCalendarConnectionError is raised when fetching existing events fails."""
        from appointment.controller.calendar import Tools

        start_date = date(2024, 3, 1)
        start_time = time(17, tzinfo=UTC)
        end_time = time(1, tzinfo=UTC)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        signed_url = signed_url_by_subscriber(subscriber)

        with freeze_time(start_date):
            make_schedule(
                calendar_id=generated_calendar.id,
                active=True,
                start_date=start_date,
                start_time=start_time,
                end_time=end_time,
                end_date=None,
                earliest_booking=1440,
                farthest_booking=20160,
                slot_duration=30,
            )

            # Mock existing_events_for_schedule to raise an exception
            def mock_existing_events_raises(*args, **kwargs):
                raise Exception('Remote calendar connection failed')

            monkeypatch.setattr(Tools, 'existing_events_for_schedule', mock_existing_events_raises)

            response = with_client.post(
                '/schedule/public/availability',
                json={'url': signed_url},
                headers=auth_headers,
            )
            assert response.status_code == 400, response.text
            data = response.json()
            assert data['detail']['id'] == 'REMOTE_CALENDAR_CONNECTION_ERROR'

    def test_meeting_link_provider_is_in_sync(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
    ):
        """Test that a an appointment's meeting_link_provider is in sync with the schedule"""

        class MockCaldavConnector:
            @staticmethod
            def __init__(self, db, redis_instance, url, user, password, subscriber_id, calendar_id):
                """We don't want to initialize a client"""
                pass

            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

            @staticmethod
            def bust_cached_events(self, all_calendars=False):
                pass

        monkeypatch.setattr(CalDavConnector, '__init__', MockCaldavConnector.__init__)
        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)
        monkeypatch.setattr(CalDavConnector, 'bust_cached_events', MockCaldavConnector.bust_cached_events)

        start_date = date(2024, 4, 1)
        start_time = time(9, tzinfo=UTC)
        start_datetime = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
        end_time = time(10, tzinfo=UTC)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        schedule = make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
            booking_confirmation=False,
            use_custom_availabilities=False,
            meeting_link_provider=models.MeetingLinkProviderType.zoom,
        )

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=start_datetime, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        signed_url = signed_url_by_subscriber(subscriber)

        # Zoom mocks so the schedule calls' to Zoom client successfully pass the try block
        mock_zoom_client = Mock()
        mock_zoom_client.create_meeting.return_value = {'id': 'mock_meeting_id'}
        mock_zoom_client.get_meeting.return_value = {'join_url': 'https://mock.zoom.us/j/12345'}

        def mock_get_zoom_client(*args, **kwargs):
            return mock_zoom_client

        monkeypatch.setattr('appointment.controller.zoom.get_zoom_client', mock_get_zoom_client)

        response = with_client.put(
            '/schedule/public/availability/request',
            json={
                's_a': slot_availability,
                'url': signed_url,
            },
        )

        assert response.status_code == 200, response.text
        data = response.json()
        slot_id = data['id']

        with with_db() as db:
            slot = repo.slot.get(db, slot_id)
            assert slot is not None
            assert isinstance(slot.appointment_id, int)
            appointment = repo.appointment.get(db, slot.appointment_id)
            assert appointment is not None
            assert appointment.meeting_link_provider == schedule.meeting_link_provider


class TestRequestScheduleAvailability:
    @pytest.fixture
    def mock_connector(self, monkeypatch):
        class MockCaldavConnector:
            @staticmethod
            def __init__(self, db, redis_instance, url, user, password, subscriber_id, calendar_id):
                """We don't want to initialize a client"""
                pass

            @staticmethod
            def list_events(self, start, end):
                return []

            @staticmethod
            def bust_cached_events(self, all_calendars=False):
                pass

        monkeypatch.setattr(CalDavConnector, '__init__', MockCaldavConnector.__init__)
        monkeypatch.setattr(CalDavConnector, 'list_events', MockCaldavConnector.list_events)
        monkeypatch.setattr(CalDavConnector, 'bust_cached_events', MockCaldavConnector.bust_cached_events)

    @pytest.fixture
    def setup_schedule(self, make_pro_subscriber, make_caldav_calendar, make_schedule):
        self.start_date = date(2024, 4, 1)
        self.start_time = time(9, tzinfo=UTC)
        self.end_time = time(10, tzinfo=UTC)

        self.subscriber = make_pro_subscriber()
        self.calendar = make_caldav_calendar(self.subscriber.id, connected=True)
        self.schedule = make_schedule(
            calendar_id=self.calendar.id,
            active=True,
            start_date=self.start_date,
            start_time=self.start_time,
            end_time=self.end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
            booking_confirmation=False,
            use_custom_availabilities=False,
            weekdays=[1, 2, 3, 4, 5],
        )
        self.signed_url = signed_url_by_subscriber(self.subscriber)

    def test_fail_and_success(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        mock_connector,
    ):
        """Test that a user can request a booking from a schedule"""
        start_date = date(2024, 4, 1)
        start_time = time(9, tzinfo=UTC)
        start_datetime = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
        end_time = time(15, tzinfo=UTC)

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return [
                    {
                        'start': start_datetime,
                        'end': datetime.combine(start_date, start_time, tzinfo=timezone.utc) + timedelta(minutes=10),
                    },
                    {
                        'start': start_datetime + timedelta(minutes=10),
                        'end': datetime.combine(start_date, start_time, tzinfo=timezone.utc) + timedelta(minutes=20),
                    },
                ]

        # Override the fixture's list_events
        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
        )

        signed_url = signed_url_by_subscriber(subscriber)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=start_datetime, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        # Check availability at the start of the schedule
        # This should throw "Slot taken" error
        response = with_client.put(
            '/schedule/public/availability/request',
            json={
                's_a': slot_availability,
                'url': signed_url,
            },
            headers=auth_headers,
        )

        assert response.status_code == 403, response.text
        data = response.json()

        assert data.get('detail')
        # I miss dot notation
        assert data.get('detail').get('id') == validation.SlotAlreadyTakenException.id_code

        # Check that sensitive fields are not in the response
        assert 'meeting_link_id' not in data
        assert 'meeting_link_url' not in data

        # Okay change up the time
        slot_availability['slot']['start'] = datetime.combine(start_date, time(11), tzinfo=timezone.utc).isoformat()
        # Check availability at the start of the schedule
        # This should work
        response = with_client.put(
            '/schedule/public/availability/request',
            json={
                's_a': slot_availability,
                'url': signed_url,
            },
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data.get('id')

        # The bookee receives the token to cancel their booking
        assert data.get('booking_tkn')

        # Check that sensitive fields are not in the response
        assert 'meeting_link_id' not in data
        assert 'meeting_link_url' not in data

        slot_id = data.get('id')

        # Look up the slot
        with with_db() as db:
            slot = repo.slot.get(db, slot_id)
            assert slot.appointment_id

    def test_success_with_no_confirmation(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        mock_connector,
    ):
        """Test that a user can request a booking from a schedule"""
        start_date = date(2024, 4, 1)
        start_time = time(9, tzinfo=UTC)
        start_datetime = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
        end_time = time(10, tzinfo=UTC)

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

        # Override the fixture's list_events
        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
            booking_confirmation=False,
            use_custom_availabilities=False,
        )

        signed_url = signed_url_by_subscriber(subscriber)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=start_datetime, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            data = response.json()

            assert data.get('id')
            assert data.get('booking_tkn')

            slot_id = data.get('id')

            # Look up the slot
            with with_db() as db:
                slot = repo.slot.get(db, slot_id)
                assert slot.appointment_id

            # Ensure we sent out an invite email and a new booking email
            assert mock.call_count == 2
            send_invite_email_call, send_new_booking_email_call = mock.call_args_list

            # Functions are stored in a tuple as the first item on the call
            assert email_tasks.send_invite_email in send_invite_email_call[0]
            assert email_tasks.send_new_booking_email in send_new_booking_email_call[0]

    def test_public_booking_uses_browser_for_attendee_and_cached_language_for_owner(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        mock_connector,
        with_test_locales,
    ):
        """Public booking captures the browser language and keeps the owner's locale for their calendar and mail."""

        start_date = date(2024, 4, 1)
        start_time = time(9, tzinfo=UTC)
        start_datetime = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
        end_time = time(10, tzinfo=UTC)

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        subscriber = make_pro_subscriber()
        with with_db() as db:
            db.add(subscriber)

            # Owner speaks English
            subscriber.language = 'en'

            db.commit()
            db.refresh(subscriber)

        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
            booking_confirmation=False,
            use_custom_availabilities=False,
        )

        signed_url = signed_url_by_subscriber(subscriber)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=start_datetime, duration=30),
            attendee=schemas.AttendeeBase(
                email='bookee@example.org', name='Hans', timezone='Europe/Berlin', language='it'
            ),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as tasks:
            # Bookee's browser sends Accept-Language: de (German)
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': signed_url,
                },
                headers={**auth_headers, 'accept-language': 'de'},
            )
            assert response.status_code == 200, response.text
            data = response.json()

            slot_id = data.get('id')

            with with_db() as db:
                slot = repo.slot.get(db, slot_id)
                assert slot.appointment_id

                appointment = repo.appointment.get(db, slot.appointment_id)
                assert slot.attendee.language == 'de'
                assert 'Appointment' in appointment.title
                assert 'Termin' not in appointment.title

            queued_languages = {call.args[0]: call.kwargs['lang'] for call in tasks.call_args_list}
            assert queued_languages[email_tasks.send_new_booking_email] == 'en'
            assert queued_languages[email_tasks.send_invite_email] == 'de'

    def test_hold_prefix_uses_owner_language_not_bookee(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        mock_connector,
    ):
        "Test that the HOLD: prefix is in the owner's language, not the bookee's."
        start_date = date(2024, 4, 1)
        start_time = time(9, tzinfo=UTC)
        start_datetime = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
        end_time = time(10, tzinfo=UTC)

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        subscriber = make_pro_subscriber()
        with with_db() as db:
            db.add(subscriber)

            # Owner speaks English
            subscriber.language = 'en'

            db.commit()
            db.refresh(subscriber)

        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
            booking_confirmation=True,
            use_custom_availabilities=False,
        )

        signed_url = signed_url_by_subscriber(subscriber)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=start_datetime, duration=30),
            attendee=schemas.AttendeeBase(email='bookee@example.org', name='Hans', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task'):
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': signed_url,
                },
                # Bookee's browser sends Accept-Language: de (German)
                headers={**auth_headers, 'accept-language': 'de'},
            )
            assert response.status_code == 200, response.text
            data = response.json()

            slot_id = data.get('id')

            with with_db() as db:
                slot = repo.slot.get(db, slot_id)
                assert slot.appointment_id

                appointment = repo.appointment.get(db, slot.appointment_id)

                # Prefix must be in English ("HOLD:"), not German ("UNBESTÄTIGT:")
                assert 'HOLD:' in appointment.title
                assert 'UNBESTÄTIGT:' not in appointment.title

                # Title body should also be in English
                assert 'Appointment' in appointment.title

    def test_fail_not_utc(self, with_client, mock_connector, setup_schedule):
        """Ensure we fail validation because we submitted a non-utc booking time"""
        booking_time = datetime.combine(self.start_date, self.start_time, tzinfo=zoneinfo.ZoneInfo('America/Vancouver'))

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=booking_time, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': self.signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 404, response.text

            data = response.json()

            assert data.get('detail', {}).get('id') == 'SLOT_NOT_FOUND'

            # Ensure we haven't sent out any emails
            assert mock.call_count == 0

    def test_fail_slot_duration_mismatch(self, with_client, mock_connector, setup_schedule):
        """Ensure we fail validation because we submitted a 60 min when the schedule only supports 30 minute slots"""
        booking_time = datetime.combine(self.start_date, self.start_time, tzinfo=timezone.utc)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=booking_time, duration=60),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': self.signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 404, response.text

            data = response.json()

            assert data.get('detail', {}).get('id') == 'SLOT_NOT_FOUND'

            # Ensure we haven't sent out any emails
            assert mock.call_count == 0

    def test_fail_on_invalid_weekday(self, with_client, mock_connector, setup_schedule):
        """Ensure we fail validation because we are booking on a Saturday and the schedule only supports bookings
        Monday through Friday."""
        booking_time = datetime.combine(date(2024, 4, 6), self.start_time, tzinfo=timezone.utc)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=booking_time, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': self.signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 404, response.text

            data = response.json()

            assert data.get('detail', {}).get('id') == 'SLOT_NOT_FOUND'

            # Ensure we haven't sent out any emails
            assert mock.call_count == 0

    def test_fail_on_before_time_range(self, with_client, mock_connector, setup_schedule):
        """Ensure we fail validation because we're booking 30 minutes before the schedule starts."""
        booking_time = datetime.combine(self.start_date, time(8, 30), tzinfo=timezone.utc)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=booking_time, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': self.signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 404, response.text

            data = response.json()

            assert data.get('detail', {}).get('id') == 'SLOT_NOT_FOUND'

            # Ensure we haven't sent out any emails
            assert mock.call_count == 0

    def test_fail_on_after_time_range(self, with_client, mock_connector, setup_schedule):
        """Ensure we fail validation because we're booking on the schedule's end time."""
        booking_time = datetime.combine(self.start_date, time(10), tzinfo=timezone.utc)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=booking_time, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': self.signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 404, response.text

            data = response.json()

            assert data.get('detail', {}).get('id') == 'SLOT_NOT_FOUND'

            # Ensure we haven't sent out any emails
            assert mock.call_count == 0

    def test_success_with_custom_availability(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        mock_connector,
    ):
        """Test that a user can request a booking from a schedule with custom availability slots"""
        start_date = date(2024, 4, 1)
        start_time = time(9)
        start_datetime = datetime.combine(start_date, start_time, tzinfo=timezone.utc)
        end_time = time(10)

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

        # Override the fixture's list_events
        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)

        subscriber = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=start_date,
            start_time=start_time,
            end_time=end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
            booking_confirmation=False,
            use_custom_availabilities=True,
        )

        signed_url = signed_url_by_subscriber(subscriber)

        slot_availability = schemas.AvailabilitySlotAttendee(
            slot=schemas.SlotBase(start=start_datetime, duration=30),
            attendee=schemas.AttendeeBase(email='hello@example.org', name='Greg', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task') as mock:
            # Check availability at the start of the schedule
            # This should work
            response = with_client.put(
                '/schedule/public/availability/request',
                json={
                    's_a': slot_availability,
                    'url': signed_url,
                },
                headers=auth_headers,
            )
            assert response.status_code == 200, response.text
            data = response.json()

            assert data.get('id')
            assert data.get('booking_tkn')

            slot_id = data.get('id')

            # Look up the slot
            with with_db() as db:
                slot = repo.slot.get(db, slot_id)
                assert slot.appointment_id

            # Ensure we sent out an invite email and a new booking email
            assert mock.call_count == 2
            send_invite_email_call, send_new_booking_email_call = mock.call_args_list

            # Functions are stored in a tuple as the first item on the call
            assert email_tasks.send_invite_email in send_invite_email_call[0]
            assert email_tasks.send_new_booking_email in send_new_booking_email_call[0]


class TestDecideScheduleAvailabilitySlot:
    start_date = datetime.now() - timedelta(days=4)
    start_date = start_date.date()
    start_time = time(9, tzinfo=UTC)
    start_datetime = datetime.combine(start_date, start_time)
    end_time = time(10, tzinfo=UTC)

    def test_confirm(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        with with_db() as db:
            subscriber = repo.subscriber.get(db, TEST_USER_ID)
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        schedule = make_schedule(
            calendar_id=generated_calendar.id,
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

        # Requested booking
        attendee = make_attendee()
        appointment = make_appointment(generated_calendar.id, status=models.AppointmentStatus.draft, slots=[])
        slot: models.Slot = make_appointment_slot(
            appointment_id=appointment.id,
            attendee_id=attendee.id,
            booking_status=models.BookingStatus.requested,
            booking_tkn='abcd',
        )[0]

        with with_db() as db:
            # Bring the db slot to our db session
            db.add(slot)
            db.add(appointment)

            slot_id = slot.id
            appointment_id = appointment.id

            slot.schedule_id = schedule.id
            db.commit()

            availability = schemas.AvailabilitySlotConfirmation(
                slot_id=slot_id, slot_token=slot.booking_tkn, owner_url=signed_url, confirmed=True
            ).model_dump()

        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
            headers=auth_headers,
        )

        with with_db() as db:
            assert response.status_code == 200, response.content

            slot = db.get(models.Slot, slot_id)
            appointment = db.get(models.Appointment, appointment_id)

            assert slot.booking_status == models.BookingStatus.booked
            assert appointment.status == models.AppointmentStatus.closed

        # Now try to confirm the same event again
        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
            headers=auth_headers,
        )

        assert response.status_code == 404, response.text

    def test_deny(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        with with_db() as db:
            subscriber = repo.subscriber.get(db, TEST_USER_ID)
        generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
        schedule = make_schedule(
            calendar_id=generated_calendar.id,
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

        # Requested booking
        attendee = make_attendee()
        appointment = make_appointment(generated_calendar.id, status=models.AppointmentStatus.draft, slots=[])
        slot: models.Slot = make_appointment_slot(
            appointment_id=appointment.id,
            attendee_id=attendee.id,
            booking_status=models.BookingStatus.requested,
            booking_tkn='abcd',
        )[0]

        with with_db() as db:
            # Bring the db slot to our db session
            db.add(slot)
            db.add(appointment)

            slot_id = slot.id
            appointment_id = appointment.id

            slot.schedule_id = schedule.id
            db.commit()

            availability = schemas.AvailabilitySlotConfirmation(
                slot_id=slot_id, slot_token=slot.booking_tkn, owner_url=signed_url, confirmed=False
            ).model_dump()

        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
            headers=auth_headers,
        )

        with with_db() as db:
            assert response.status_code == 200, response.content

            slot = db.get(models.Slot, slot_id)
            appointment = db.get(models.Appointment, appointment_id)

            assert slot is not None
            assert slot.booking_status == models.BookingStatus.declined
            assert appointment is not None

        # Now try to deny the same event again
        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
            headers=auth_headers,
        )

        assert response.status_code == 404, response.text

    def test_confirm_fails_when_logged_in_user_is_not_owner(
        self,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        # Owner is a different subscriber; logged-in user (auth_headers) is TEST_USER_ID
        owner = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(owner.id, connected=True)
        schedule = make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=self.start_date,
            start_time=self.start_time,
            end_time=self.end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
        )
        signed_url = signed_url_by_subscriber(owner)

        attendee = make_attendee()
        appointment = make_appointment(generated_calendar.id, status=models.AppointmentStatus.draft, slots=[])
        slot: models.Slot = make_appointment_slot(
            appointment_id=appointment.id,
            attendee_id=attendee.id,
            booking_status=models.BookingStatus.requested,
            booking_tkn='abcd',
        )[0]

        with with_db() as db:
            db.add(slot)
            db.add(appointment)
            slot.schedule_id = schedule.id
            db.commit()
            slot_id = slot.id

        availability = schemas.AvailabilitySlotConfirmation(
            slot_id=slot_id, slot_token=slot.booking_tkn, owner_url=signed_url, confirmed=True
        ).model_dump()

        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
            headers=auth_headers,
        )

        assert response.status_code == 400, response.text
        assert response.json()['detail']['id'] == 'INVALID_LINK'

        with with_db() as db:
            slot = db.get(models.Slot, slot_id)
            assert slot.booking_status == models.BookingStatus.requested

    def test_deny_fails_when_logged_in_user_is_not_owner(
        self,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        # Owner is a different subscriber; logged-in user (auth_headers) is TEST_USER_ID
        owner = make_pro_subscriber()
        generated_calendar = make_caldav_calendar(owner.id, connected=True)
        schedule = make_schedule(
            calendar_id=generated_calendar.id,
            active=True,
            start_date=self.start_date,
            start_time=self.start_time,
            end_time=self.end_time,
            end_date=None,
            earliest_booking=1440,
            farthest_booking=20160,
            slot_duration=30,
        )
        signed_url = signed_url_by_subscriber(owner)

        attendee = make_attendee()
        appointment = make_appointment(generated_calendar.id, status=models.AppointmentStatus.draft, slots=[])
        slot: models.Slot = make_appointment_slot(
            appointment_id=appointment.id,
            attendee_id=attendee.id,
            booking_status=models.BookingStatus.requested,
            booking_tkn='abcd',
        )[0]

        with with_db() as db:
            db.add(slot)
            db.add(appointment)
            slot.schedule_id = schedule.id
            db.commit()
            slot_id = slot.id

        availability = schemas.AvailabilitySlotConfirmation(
            slot_id=slot_id, slot_token=slot.booking_tkn, owner_url=signed_url, confirmed=False
        ).model_dump()

        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
            headers=auth_headers,
        )

        assert response.status_code == 400, response.text
        assert response.json()['detail']['id'] == 'INVALID_LINK'

        with with_db() as db:
            slot = db.get(models.Slot, slot_id)
            assert slot.booking_status == models.BookingStatus.requested

    def test_fails_when_unauthenticated(self, with_client):
        """Unauthenticated requests are rejected with 401 before any body validation."""
        availability = schemas.AvailabilitySlotConfirmation(
            slot_id=1,
            slot_token='token',
            owner_url='https://example.com/owner/',
            confirmed=True,
        ).model_dump()

        response = with_client.put(
            '/schedule/public/availability/booking',
            json=availability,
        )

        assert response.status_code == 401, response.text
        assert response.json()['detail']['id'] == 'INVALID_TOKEN'


class TestCancelScheduleAvailabilitySlot:
    @pytest.fixture
    def setup_slot(
        self, with_db, make_caldav_calendar, make_schedule, make_appointment, make_appointment_slot, make_attendee
    ):
        """Creates a schedule with a single slot, returns a function to configure status and start of that slot"""

        def _setup_slot(booking_status=models.BookingStatus.requested, start=None):
            with with_db() as db:
                subscriber = repo.subscriber.get(db, TEST_USER_ID)
            generated_calendar = make_caldav_calendar(subscriber.id, connected=True)
            schedule = make_schedule(calendar_id=generated_calendar.id, active=True)
            attendee = make_attendee()
            appointment = make_appointment(generated_calendar.id, status=models.AppointmentStatus.opened, slots=[])
            slot = make_appointment_slot(
                appointment_id=appointment.id,
                attendee_id=attendee.id,
                booking_status=booking_status,
                booking_tkn='abcd',
                start=start or datetime.now() + timedelta(days=1),
            )[0]

            with with_db() as db:
                db.add(slot)
                slot.schedule_id = schedule.id
                db.commit()
                return slot.id

        return _setup_slot

    @pytest.mark.parametrize('booking_status', [models.BookingStatus.requested, models.BookingStatus.booked])
    def test_cancel(self, with_db, with_client, setup_slot, booking_status):
        slot_id = setup_slot(booking_status)
        data = schemas.AvailabilitySlotCancel(slot_id=slot_id, slot_token='abcd').model_dump()

        with (
            patch('appointment.controller.calendar.Tools.send_cancel_vevent') as mock_send_cancel,
            patch('fastapi.BackgroundTasks.add_task') as mock_add_task,
        ):
            # No auth headers, the bookee is not logged in
            response = with_client.put('/schedule/public/availability/cancel', json=data)

            assert response.status_code == 200, response.text
            mock_send_cancel.assert_called_once()
            assert mock_send_cancel.call_args.kwargs['cancelled_by_attendee'] is True

            # The owner is notified about the cancellation
            mock_add_task.assert_called_once()
            assert email_tasks.send_booker_cancelled_email in mock_add_task.call_args[0]

        with with_db() as db:
            slot = db.get(models.Slot, slot_id)
            assert slot.booking_status == models.BookingStatus.cancelled

        # Cancelling the same slot again fails
        response = with_client.put('/schedule/public/availability/cancel', json=data)
        assert response.status_code == 404, response.text

    @pytest.mark.parametrize('error', [EventCouldNotBeDeleted(), Exception('Event not found')])
    def test_cancel_completes_if_remote_event_deletion_fails(self, with_db, with_client, setup_slot, error):
        slot_id = setup_slot(models.BookingStatus.booked)
        data = schemas.AvailabilitySlotCancel(slot_id=slot_id, slot_token='abcd').model_dump()

        with (
            patch('appointment.routes.schedule.delete_remote_event', side_effect=error) as mock_delete,
            patch('appointment.controller.calendar.Tools.send_cancel_vevent') as mock_send_cancel,
            patch('fastapi.BackgroundTasks.add_task') as mock_add_task,
            patch('appointment.routes.schedule.sentry_sdk.capture_exception') as mock_capture,
        ):
            response = with_client.put('/schedule/public/availability/cancel', json=data)

            assert response.status_code == 200, response.text
            mock_delete.assert_called_once()
            mock_capture.assert_called_once_with(error)

            # Bookee and owner are still notified
            mock_send_cancel.assert_called_once()
            assert email_tasks.send_booker_cancelled_email in mock_add_task.call_args[0]

        with with_db() as db:
            assert db.get(models.Slot, slot_id).booking_status == models.BookingStatus.cancelled

    # Both bookee endpoints share the same validation, failures are tested for each of them
    endpoints = pytest.mark.parametrize(
        'method,url',
        [('put', '/schedule/public/availability/cancel'), ('post', '/schedule/public/availability/cancel/details')],
    )

    @endpoints
    def test_fails_with_wrong_token(self, with_db, with_client, setup_slot, method, url):
        slot_id = setup_slot()
        data = schemas.AvailabilitySlotCancel(slot_id=slot_id, slot_token='wrong').model_dump()

        response = getattr(with_client, method)(url, json=data)
        assert response.status_code == 404, response.text

        with with_db() as db:
            assert db.get(models.Slot, slot_id).booking_status == models.BookingStatus.requested

    @endpoints
    @pytest.mark.parametrize('booking_status', [models.BookingStatus.declined, models.BookingStatus.cancelled])
    def test_fails_for_closed_booking(self, with_client, setup_slot, booking_status, method, url):
        slot_id = setup_slot(booking_status)
        data = schemas.AvailabilitySlotCancel(slot_id=slot_id, slot_token='abcd').model_dump()

        response = getattr(with_client, method)(url, json=data)
        assert response.status_code == 404, response.text

    @endpoints
    def test_fails_for_past_booking(self, with_client, setup_slot, method, url):
        slot_id = setup_slot(models.BookingStatus.booked, start=datetime.now() - timedelta(days=1))
        data = schemas.AvailabilitySlotCancel(slot_id=slot_id, slot_token='abcd').model_dump()

        response = getattr(with_client, method)(url, json=data)
        assert response.status_code == 404, response.text

    @pytest.mark.parametrize('booking_status', [models.BookingStatus.requested, models.BookingStatus.booked])
    def test_details(self, with_db, with_client, setup_slot, booking_status):
        slot_id = setup_slot(booking_status)
        data = schemas.AvailabilitySlotCancel(slot_id=slot_id, slot_token='abcd').model_dump()

        # No auth headers, the bookee is not logged in
        response = with_client.post('/schedule/public/availability/cancel/details', json=data)
        assert response.status_code == 200, response.text
        details = response.json()

        with with_db() as db:
            slot = db.get(models.Slot, slot_id)
            assert details['slot']['id'] == slot_id
            assert details['slot']['slug'] == slot.appointment.slug
            assert details['slot']['booking_status'] == booking_status.value
            assert details['slot']['duration'] == slot.duration
            assert details['attendee']['email'] == slot.attendee.email
            assert details['attendee']['name'] == slot.attendee.name

            # Retrieving details doesn't change the booking
            assert slot.booking_status == booking_status

        # The token is only known by the bookee and is not returned again
        assert 'booking_tkn' not in details['slot']
