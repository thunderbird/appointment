import datetime
import re
from unittest.mock import MagicMock

from babel.dates import format_date
import pytest
from starlette_context import request_cycle_context

from appointment.controller.mailer import (
    BookerCancelledMail,
    CancelMail,
    ConfirmationMail,
    RejectionMail,
    ZoomMeetingFailedMail,
    InvitationMail,
    NewBookingMail,
    PendingRequestMail,
    Attachment,
)
from appointment.database import schemas
from appointment.defines import PRIVACY_POLICY_URL, SUPPORTED_LOCALES, TERMS_URL
from appointment.middleware.l10n import L10n


class TestMailer:
    def test_invite(self, with_l10n):
        fake_email = 'to@example.org'

        mailer = InvitationMail(
            to=fake_email,
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        assert mailer.html()
        assert mailer.text()

    def test_footer_legal_links(self, with_l10n):
        mailer = InvitationMail(
            to='to@example.org',
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        html = mailer.html()
        assert f'href="{PRIVACY_POLICY_URL}"' in html
        assert f'href="{TERMS_URL}"' in html

    def test_footer_names_company(self, with_l10n):
        mailer = InvitationMail(
            to='to@example.org',
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        html = mailer.html()
        assert 'Thunderbird Technologies Corporation. Proudly part of the Mozilla family.' in html
        assert 'MZLA' not in html
        assert 'thunderbirds-new-home' not in html

    def test_footer_names_company_in_german(self):
        with request_cycle_context({'l10n': L10n().get_fluent_with_header('de')}):
            mailer = InvitationMail(
                to='to@example.org',
                name='fake',
                email='fake@example.org',
                schedule_name='test',
                attendee_email='fake@example.org',
                date=datetime.datetime.now(),
                duration=30,
                attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
            )
            html = mailer.html()
        assert 'Thunderbird Technologies Corporation. Wir sind stolz darauf, Teil der Mozilla-Familie zu sein.' in html
        assert 'MZLA' not in html

    def test_invite_without_meeting_link(self, with_l10n):
        mailer = InvitationMail(
            to='to@example.org',
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        assert 'meeting_link_url' not in mailer.html()
        assert 'Join Meeting' not in mailer.text()

    def test_invite_with_meeting_link(self, with_l10n):
        meeting_url = 'https://zoom.us/j/12345'

        mailer = InvitationMail(
            to='to@example.org',
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
            meeting_link_url=meeting_url,
        )
        assert meeting_url in mailer.html()
        assert meeting_url in mailer.text()

    def test_invite_cancel_url(self, with_l10n):
        cancel_url = 'https://example.org/booking/cancel/1/abcd'
        params = dict(
            to='to@example.org',
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )

        mailer = InvitationMail(**params, cancel_url=cancel_url)
        assert cancel_url in mailer.html()
        assert cancel_url in mailer.text()

        # Without a cancel url there is no cancel action
        mailer = InvitationMail(**params)
        assert 'Cancel booking' not in mailer.html()
        assert 'cancel' not in mailer.text().lower()

    def test_confirm(self, faker, with_l10n):
        confirm_url = 'https://example.org/yes'
        deny_url = 'https://example.org/no'
        fake_email = 'to@example.org'
        now = datetime.datetime.now()
        attendee = schemas.AttendeeBase(email=faker.email(), name=faker.name(), timezone='Europe/Berlin')

        mailer = ConfirmationMail(
            confirm_url,
            deny_url,
            attendee.name,
            attendee.email,
            now,
            to=fake_email,
            duration=30,
            schedule_name='Team office hours',
            appointment_slug='test-slug',
            lang='en',
        )
        assert mailer.html()
        assert mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert 'Team office hours' in content, fault
            assert confirm_url in content, fault
            assert deny_url in content, fault
            assert attendee.name in content, fault
            assert attendee.email in content, fault

    def test_new_booking(self, faker, with_l10n):
        fake_email = 'to@example.org'
        now = datetime.datetime.now()
        attendee = schemas.AttendeeBase(email=faker.email(), name=faker.name(), timezone='Europe/Berlin')

        mailer = NewBookingMail(attendee.name, attendee.email, now, 1, 'test schedule', lang='en', to=fake_email)
        assert '1 minute</span>' in mailer.html()
        assert mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert attendee.name in content, fault
            assert attendee.email in content, fault

    def test_booker_cancelled(self, faker, with_l10n):
        fake_email = 'to@example.org'
        attendee = schemas.AttendeeBase(email=faker.email(), name=faker.name(), timezone='Europe/Berlin')

        mailer = BookerCancelledMail(
            attendee.name, attendee.email, datetime.datetime.now(), 30, 'test', lang='en', to=fake_email
        )
        assert mailer.subject == f'{attendee.name} cancelled their booking'
        assert 'has cancelled their booking in test' in mailer.html()
        assert '30 minutes</span>' in mailer.html()
        assert 'cancelled their booking for' in mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert attendee.name in content, fault
            assert attendee.email in content, fault

    def test_pending(self, faker, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        now = datetime.datetime.now()
        fake_email = 'to@example.org'

        mailer = PendingRequestMail(
            owner_name=subscriber.name,
            owner_email=subscriber.email,
            attendee_email=fake_email,
            schedule_name='test',
            date=now,
            duration=30,
            to=fake_email,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        assert mailer.html()
        assert mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert subscriber.name in content, fault

    def test_pending_cancel_url(self, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        cancel_url = 'https://example.org/booking/cancel/1/abcd'
        params = dict(
            owner_name=subscriber.name,
            owner_email=subscriber.email,
            attendee_email='to@example.org',
            schedule_name='test',
            date=datetime.datetime.now(),
            duration=30,
            to='to@example.org',
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )

        mailer = PendingRequestMail(**params, cancel_url=cancel_url)
        assert cancel_url in mailer.html()
        assert cancel_url in mailer.text()

        # Without a cancel url there is no cancel action
        mailer = PendingRequestMail(**params)
        assert 'Cancel booking' not in mailer.html()
        assert 'cancel' not in mailer.text().lower()

    def test_reject(self, faker, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        now = datetime.datetime.now()
        fake_email = 'to@example.org'

        mailer = RejectionMail(
            owner_name=subscriber.name,
            owner_email=subscriber.email,
            attendee_email=fake_email,
            schedule_name='test',
            date=now,
            duration=30,
            to=fake_email,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        assert mailer.html()
        assert mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert subscriber.name in content, fault

    def test_cancel(self, faker, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        now = datetime.datetime.now()
        fake_email = 'to@example.org'

        mailer = CancelMail(
            owner_name=subscriber.name,
            owner_email=subscriber.email,
            attendee_email=fake_email,
            schedule_name='test',
            date=now,
            duration=30,
            to=fake_email,
            lang='en',
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        assert mailer.html()
        assert mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert subscriber.name in content, fault
            assert f'by {subscriber.name}' in content or f'{subscriber.name} cancelled' in content, fault

    def test_cancel_by_attendee(self, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        fake_email = 'to@example.org'

        mailer = CancelMail(
            owner_name=subscriber.name,
            owner_email=subscriber.email,
            attendee_email=fake_email,
            schedule_name='test',
            date=datetime.datetime.now(),
            duration=30,
            to=fake_email,
            lang='en',
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
            cancelled_by_attendee=True,
        )

        # The bookee is told that they cancelled, not the owner
        assert 'You CANCELLED' in mailer.html()
        assert 'You cancelled' in mailer.text()
        for content in [mailer.text(), mailer.html()]:
            assert subscriber.name in content
            assert f'by {subscriber.name}' not in content
            assert f'{subscriber.name} cancelled' not in content

    def test_cancel_icons_attached_alongside_html_with_ics_present(self, faker, with_l10n, make_pro_subscriber):
        """Regression test: adding the ics attachment used to reindex message.get_payload(), causing icons
        attached afterwards to end up as siblings of the ics part instead of the html part, so their cids
        never resolved correctly in mail clients."""
        subscriber = make_pro_subscriber()

        mailer = CancelMail(
            owner_name=subscriber.name,
            owner_email=subscriber.email,
            attendee_email='to@example.org',
            schedule_name='test',
            date=datetime.datetime.now(),
            duration=30,
            to='to@example.org',
            lang='en',
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )
        message = mailer.build()

        html_part = next(part for part in message.walk() if part.get_content_type() == 'text/html')
        referenced_cids = set(re.findall(r'cid:([\w.\-]+)', html_part.get_content()))
        assert referenced_cids, 'expected the html to reference at least one cid image'

        html_container = next(
            part for part in message.walk() if part.is_multipart() and html_part in part.get_payload()
        )
        sibling_cids = {
            part.get('Content-ID').strip('<>') for part in html_container.get_payload() if part.get('Content-ID')
        }

        assert referenced_cids <= sibling_cids, (
            f'html references {referenced_cids} but only {sibling_cids} are attached alongside it'
        )

    def test_zoom_invite_failed(self, faker, with_l10n):
        fake_title = faker.name()
        fake_email = 'to@example.org'

        mailer = ZoomMeetingFailedMail(appointment_title=fake_title, to=fake_email)
        assert mailer.html()
        assert mailer.text()

        for idx, content in enumerate([mailer.text(), mailer.html()]):
            fault = 'text' if idx == 0 else 'html'
            assert fake_title in content, fault

    def test_send_builds_message_before_smtp_connection(self, with_l10n, monkeypatch):
        """Message must be fully built before the SMTP connection is opened,
        otherwise slow template rendering / file I/O can cause the server to
        timeout waiting for the MAIL FROM command (451 4.4.2)."""
        call_order = []

        mailer = InvitationMail(
            to='to@example.org',
            name='fake',
            email='fake@example.org',
            schedule_name='test',
            attendee_email='fake@example.org',
            date=datetime.datetime.now(),
            duration=30,
            attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
        )

        original_build = mailer.build

        def tracked_build():
            call_order.append('build')
            return original_build()

        mailer.build = tracked_build

        mock_smtp_instance = MagicMock()

        def tracked_smtp(*args, **kwargs):
            call_order.append('smtp_connect')
            return mock_smtp_instance

        monkeypatch.setenv('SMTP_SECURITY', 'NONE')
        monkeypatch.setenv('SMTP_URL', 'localhost')
        monkeypatch.setenv('SMTP_PORT', '25')
        monkeypatch.setattr('smtplib.SMTP', tracked_smtp)

        mailer.send()

        assert call_order.index('build') < call_order.index('smtp_connect')

    @pytest.mark.skipif('de' not in SUPPORTED_LOCALES, reason='Requires the German catalog')
    def test_booking_emails_use_correct_language(self, faker):
        """Bookee's invite email should be in German (bookee's language from context),
        while the owner's new-booking email should be in English (owner's explicit lang).

        This simulates a German-speaking bookee booking with an English-speaking owner.
        """
        now = datetime.datetime.now()
        attendee = schemas.AttendeeBase(email=faker.email(), name=faker.name(), timezone='Europe/Berlin')

        # Set up a German context (simulating bookee's Accept-Language: de)
        l10n_plugin = L10n()
        l10n_fn = l10n_plugin.get_fluent_with_header('de')

        with request_cycle_context({'l10n': l10n_fn}):
            # InvitationMail goes to the bookee — no explicit lang, uses context (German)
            invite_mail = InvitationMail(
                to='bookee@example.org',
                name='Owner Name',
                email='owner@example.org',
                schedule_name='test',
                attendee_email='bookee@example.org',
                date=now,
                duration=30,
                attachments=[Attachment(mime=('text', 'calendar'), filename='test.ics', data=b'')],
            )

            # Subject should be in German (bookee's context language)
            assert 'Buchung bestätigt' in invite_mail.subject
            assert 'Booking confirmed' not in invite_mail.subject
            assert invite_mail.lang == 'de'
            assert invite_mail.day == format_date(now, format='full', locale='de')

            # NewBookingMail goes to the owner — explicit lang='en' (owner's language)
            new_booking_mail = NewBookingMail(
                attendee.name,
                attendee.email,
                now,
                30,
                'Test Schedule',
                to='owner@example.org',
                lang='en',
            )

            # Subject should be in English (owner's language), not German
            assert 'new confirmed booking' in new_booking_mail.subject
            assert 'bestätigte Terminbuchung' not in new_booking_mail.subject

            # Text body should also be in English
            text = new_booking_mail.text()
            assert 'has just booked' in text
            assert 'hat soeben' not in text

    def test_owner_notification_without_saved_locale_uses_default(self, monkeypatch):
        from appointment.tasks.emails import send_new_booking_email

        sent = []
        monkeypatch.setattr(NewBookingMail, 'send', lambda mail: sent.append(mail))
        with request_cycle_context({'l10n': L10n().get_fluent_with_header('de-DE')}):
            send_new_booking_email(
                'Attendee', 'attendee@example.org', datetime.datetime.now(), 30, 'owner@example.org', 'Schedule', None
            )

        assert len(sent) == 1
        assert sent[0].lang == 'en'
        assert 'new confirmed booking' in sent[0].subject
