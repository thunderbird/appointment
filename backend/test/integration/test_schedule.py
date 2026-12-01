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

    def test_event_title_uses_bookee_language_instead_of_owner(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_pro_subscriber,
        make_caldav_calendar,
        make_schedule,
        mock_connector,
    ):
        "Test that the event title is in the owner's language, not the bookee's."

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
            attendee=schemas.AttendeeBase(email='bookee@example.org', name='Hans', timezone='Europe/Berlin'),
        ).model_dump(mode='json')

        with patch('fastapi.BackgroundTasks.add_task'):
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
                # The title must be in the owner's language (English), not the
                # bookee's language (German), regardless of Accept-Language header.
                assert 'Appointment' in appointment.title
                assert 'Termin' not in appointment.title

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


def _next_weekday_start(days_ahead=7, hour=10):
    """A weekday (Mon-Fri) datetime in the near future at the given UTC hour"""
    start = datetime.now(timezone.utc) + timedelta(days=days_ahead)
    while start.weekday() >= 5:
        start += timedelta(days=1)
    return start.replace(hour=hour, minute=0, second=0, microsecond=0)


def _setup_booked_booking(
    with_db,
    make_caldav_calendar,
    make_schedule,
    make_appointment,
    make_appointment_slot,
    make_attendee,
    start,
    booking_confirmation=True,
):
    """Create a schedule owned by the test user and a booked slot on it at `start` (naive UTC).

    Returns a dict of ids, since the factory objects are detached.
    """
    with with_db() as db:
        subscriber = repo.subscriber.get(db, TEST_USER_ID)
        subscriber_id = subscriber.id
    calendar = make_caldav_calendar(subscriber_id, connected=True)
    schedule = make_schedule(
        calendar_id=calendar.id,
        active=True,
        start_date=(start - timedelta(days=7)).date(),
        start_time=time(8, tzinfo=UTC),
        end_time=time(18, tzinfo=UTC),
        end_date=None,
        earliest_booking=1440,
        farthest_booking=20160,
        slot_duration=30,
        booking_confirmation=booking_confirmation,
    )
    attendee = make_attendee()
    appointment = make_appointment(calendar.id, status=models.AppointmentStatus.closed, slots=[])
    slot = make_appointment_slot(
        appointment_id=appointment.id,
        start=start,
        duration=30,
        attendee_id=attendee.id,
        booking_status=models.BookingStatus.booked,
    )[0]
    with with_db() as db:
        # Bring the objects to our db session to capture their ids and link
        # the slot to the schedule
        db.add(slot)
        db.add(appointment)
        slot.schedule_id = schedule.id
        db.commit()
        ids = {
            'calendar_id': calendar.id,
            'schedule_id': schedule.id,
            'appointment_id': appointment.id,
            'appointment_uuid': str(appointment.uuid),
            'slot_id': slot.id,
            'attendee_id': attendee.id,
        }
    return ids


def _modify_payload(slot_id, new_start, title='Modified Appointment', notes='We need to move this.'):
    return schemas.AppointmentModifyRequest(
        title=title, slot_id=slot_id, start=new_start, notes=notes
    ).model_dump(mode='json')


class TestModifyAppointment:
    """Tests for the owner-facing endpoint PUT /apmt/{id}/modify"""

    @pytest.fixture
    def mock_connector(self, monkeypatch):
        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

            @staticmethod
            def bust_cached_events(self, all_calendars=False):
                pass

        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)
        monkeypatch.setattr(CalDavConnector, 'bust_cached_events', MockCaldavConnector.bust_cached_events)

    def test_modify_booked_slot(
        self,
        mock_connector,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        start = _next_weekday_start()
        new_start = start + timedelta(hours=2)
        ids = _setup_booked_booking(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            start.replace(tzinfo=None),
        )

        response = with_client.put(
            f"/apmt/{ids['appointment_id']}/modify",
            json=_modify_payload(ids['slot_id'], new_start),
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()['title'] == 'Modified Appointment'

        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            assert db_slot.start == new_start.replace(tzinfo=None)
            assert db_slot.booking_status == models.BookingStatus.modified
            # The original start is preserved for a potential revert, and the
            # booker got a fresh decision token with a one day expiry
            assert db_slot.modified_from_start == start.replace(tzinfo=None)
            assert db_slot.booking_tkn is not None
            assert db_slot.booking_expires_at > datetime.now()
            assert db_slot.booking_expires_at < datetime.now() + timedelta(days=1, hours=1)

    def test_modify_onto_db_booked_slot_is_refused(
        self,
        mock_connector,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        start = _next_weekday_start()
        new_start = start + timedelta(hours=2)
        ids = _setup_booked_booking(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            start.replace(tzinfo=None),
        )

        # Another booked slot on the same schedule already occupies the target time
        other_appointment = make_appointment(
            ids['calendar_id'], status=models.AppointmentStatus.closed, slots=[]
        )
        other_slot = make_appointment_slot(
            appointment_id=other_appointment.id,
            start=new_start.replace(tzinfo=None),
            duration=30,
            attendee_id=ids['attendee_id'],
            booking_status=models.BookingStatus.booked,
        )[0]
        with with_db() as db:
            db.add(other_slot)
            other_slot.schedule_id = ids['schedule_id']
            db.commit()

        response = with_client.put(
            f"/apmt/{ids['appointment_id']}/modify",
            json=_modify_payload(ids['slot_id'], new_start),
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text
        assert response.json()['detail']['id'] == validation.SlotAlreadyTakenException.id_code

        # The original booking is untouched
        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            assert db_slot.start == start.replace(tzinfo=None)
            assert db_slot.booking_status == models.BookingStatus.booked
            assert db_slot.modified_from_start is None

    def test_modify_onto_remote_busy_slot_is_refused(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        start = _next_weekday_start()
        new_start = start + timedelta(hours=2)

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, range_start, range_end):
                # The target time is blocked by an event on the remote calendar
                return [{'start': new_start, 'end': new_start + timedelta(minutes=30)}]

            @staticmethod
            def bust_cached_events(self, all_calendars=False):
                pass

        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)
        monkeypatch.setattr(CalDavConnector, 'bust_cached_events', MockCaldavConnector.bust_cached_events)

        ids = _setup_booked_booking(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            start.replace(tzinfo=None),
        )

        response = with_client.put(
            f"/apmt/{ids['appointment_id']}/modify",
            json=_modify_payload(ids['slot_id'], new_start),
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text
        assert response.json()['detail']['id'] == validation.SlotAlreadyTakenException.id_code

        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            assert db_slot.start == start.replace(tzinfo=None)
            assert db_slot.booking_status == models.BookingStatus.booked

    def test_availability_for_day(
        self,
        monkeypatch,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        start = _next_weekday_start()

        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, range_start, range_end):
                # Block the 10:00 slot on the remote calendar
                return [{'start': start, 'end': start + timedelta(minutes=30)}]

            @staticmethod
            def bust_cached_events(self, all_calendars=False):
                pass

        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)
        monkeypatch.setattr(CalDavConnector, 'bust_cached_events', MockCaldavConnector.bust_cached_events)

        _setup_booked_booking(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            start.replace(tzinfo=None),
        )

        response = with_client.get(
            f'/schedule/availability_for_day?date={start.date().isoformat()}',
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text

        returned_starts = [datetime.fromisoformat(s['start']) for s in response.json()]
        assert len(returned_starts) > 0
        # All returned slots are on the requested day
        assert all(s.date() == start.date() for s in returned_starts)
        # The remote-blocked slot is not offered, the following one is
        assert start not in returned_starts
        assert start + timedelta(minutes=30) in returned_starts

    def test_modify_appointment_not_found(self, mock_connector, with_client):
        response = with_client.put(
            '/apmt/99999/modify',
            json=_modify_payload(1, _next_weekday_start()),
            headers=auth_headers,
        )
        assert response.status_code == 404, response.text

    def test_modify_appointment_not_authorized(
        self,
        mock_connector,
        with_client,
        with_db,
        make_basic_subscriber,
        make_caldav_calendar,
        make_appointment,
    ):
        # An appointment owned by another subscriber
        other = make_basic_subscriber()
        other_calendar = make_caldav_calendar(other.id, connected=True)
        other_appointment = make_appointment(other_calendar.id)
        with with_db() as db:
            other_slot_id = (
                db.query(models.Slot).filter(models.Slot.appointment_id == other_appointment.id).first().id
            )

        response = with_client.put(
            f'/apmt/{other_appointment.id}/modify',
            json=_modify_payload(other_slot_id, _next_weekday_start()),
            headers=auth_headers,
        )
        assert response.status_code == 403, response.text
        assert response.json()['detail']['id'] == 'APPOINTMENT_NOT_AUTH'


class TestDecideScheduleAvailabilityModify:
    """Tests for the booker-facing endpoint PUT /schedule/public/availability/modify"""

    @pytest.fixture
    def mock_connector(self, monkeypatch):
        class MockCaldavConnector:
            @staticmethod
            def get_busy_time(self, calendar_ids, start, end):
                return []

            @staticmethod
            def bust_cached_events(self, all_calendars=False):
                pass

        monkeypatch.setattr(CalDavConnector, 'get_busy_time', MockCaldavConnector.get_busy_time)
        monkeypatch.setattr(CalDavConnector, 'bust_cached_events', MockCaldavConnector.bust_cached_events)

    def _setup_modified_booking(
        self,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        """A booked slot that the owner has proposed a modification for.

        Returns (ids, old_start, new_start, token) with naive UTC starts.
        The schedule requires booking confirmation, so these tests also prove
        that a modification does not re-enter owner approval.
        """
        start = _next_weekday_start()
        new_start = start + timedelta(hours=2)
        ids = _setup_booked_booking(
            with_db,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
            start.replace(tzinfo=None),
            booking_confirmation=True,
        )

        response = with_client.put(
            f"/apmt/{ids['appointment_id']}/modify",
            json=_modify_payload(ids['slot_id'], new_start),
            headers=auth_headers,
        )
        assert response.status_code == 200, response.text

        with with_db() as db:
            token = db.get(models.Slot, ids['slot_id']).booking_tkn
        assert token is not None

        return ids, start.replace(tzinfo=None), new_start.replace(tzinfo=None), token

    @staticmethod
    def _decide_payload(slot_id, token, confirmed):
        return schemas.AvailabilitySlotModify(
            slot_id=slot_id, slot_token=token, confirmed=confirmed
        ).model_dump()

    def test_confirm_modification_moves_remote_event(
        self,
        monkeypatch,
        mock_connector,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        saved_events = []

        def fake_save_event(
            self,
            event,
            attendee=None,
            organizer=None,
            organizer_email=None,
            send_google_notification=False,
            booking_confirmation=False,
        ):
            saved_events.append(event)
            return event

        monkeypatch.setattr(CalDavConnector, 'save_event', fake_save_event)

        ids, old_start, new_start, token = self._setup_modified_booking(
            with_db,
            with_client,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
        )

        response = with_client.put(
            '/schedule/public/availability/modify',
            json=self._decide_payload(ids['slot_id'], token, True),
        )
        assert response.status_code == 200, response.text

        # The remote event was re-saved at the new time under the same identity
        assert len(saved_events) == 1
        assert saved_events[0].start == new_start.replace(tzinfo=timezone.utc)
        assert str(saved_events[0].uuid) == ids['appointment_uuid']

        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            # Booked at the new time without re-entering owner approval, and
            # the modification state is cleared
            assert db_slot.booking_status == models.BookingStatus.booked
            assert db_slot.start == new_start
            assert db_slot.modified_from_start is None
            assert db_slot.booking_tkn is None
            assert db_slot.booking_expires_at is None

    def test_cancel_modification_deletes_remote_event(
        self,
        monkeypatch,
        mock_connector,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        deleted_uids = []

        def fake_delete_event(self, uid, *args, **kwargs):
            deleted_uids.append(uid)
            return True

        monkeypatch.setattr(CalDavConnector, 'delete_event', fake_delete_event)

        ids, old_start, new_start, token = self._setup_modified_booking(
            with_db,
            with_client,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
        )

        response = with_client.put(
            '/schedule/public/availability/modify',
            json=self._decide_payload(ids['slot_id'], token, False),
        )
        assert response.status_code == 200, response.text

        # The remote event was deleted
        assert deleted_uids == [ids['appointment_uuid']]

        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            assert db_slot.booking_status == models.BookingStatus.cancelled
            assert db_slot.modified_from_start is None
            assert db_slot.booking_tkn is None

    def test_decision_with_wrong_token_is_not_found(
        self,
        mock_connector,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        ids, old_start, new_start, token = self._setup_modified_booking(
            with_db,
            with_client,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
        )

        response = with_client.put(
            '/schedule/public/availability/modify',
            json=self._decide_payload(ids['slot_id'], 'wrong-token', True),
        )
        assert response.status_code == 404, response.text

        # The modification is still undecided
        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            assert db_slot.booking_status == models.BookingStatus.modified
            assert db_slot.start == new_start

    def test_decision_after_expiry_reverts_modification(
        self,
        mock_connector,
        with_db,
        with_client,
        make_caldav_calendar,
        make_schedule,
        make_appointment,
        make_appointment_slot,
        make_attendee,
    ):
        ids, old_start, new_start, token = self._setup_modified_booking(
            with_db,
            with_client,
            make_caldav_calendar,
            make_schedule,
            make_appointment,
            make_appointment_slot,
            make_attendee,
        )

        # Expire the modification token
        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            db_slot.booking_expires_at = datetime.now() - timedelta(minutes=5)
            db.commit()

        response = with_client.put(
            '/schedule/public/availability/modify',
            json=self._decide_payload(ids['slot_id'], token, True),
        )
        assert response.status_code == 404, response.text

        # The slot reverted to the original booking
        with with_db() as db:
            db_slot = db.get(models.Slot, ids['slot_id'])
            assert db_slot.booking_status == models.BookingStatus.booked
            assert db_slot.start == old_start
            assert db_slot.modified_from_start is None
            assert db_slot.booking_tkn is None
            assert db_slot.booking_expires_at is None
