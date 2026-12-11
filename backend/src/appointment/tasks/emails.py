import logging
import os

import sentry_sdk

from appointment.controller.mailer import (
    PendingRequestMail,
    ConfirmationMail,
    InvitationMail,
    ZoomMeetingFailedMail,
    RejectionMail,
    NewBookingMail,
    CancelMail,
    BookerCancelledMail,
)
from appointment.defines import APP_ENV_DEV
from appointment.middleware.l10n import resolve_locale


def send_invite_email(
    owner_name,
    owner_email,
    schedule_name,
    attendee_email,
    date,
    duration,
    to,
    attachment,
    lang,
    meeting_link_url=None,
    cancel_url=None,
):
    try:
        mail = InvitationMail(
            schedule_name=schedule_name,
            attendee_email=attendee_email,
            name=owner_name,
            email=owner_email,
            date=date,
            duration=duration,
            to=to,
            attachments=[attachment],
            lang=resolve_locale(lang),
            meeting_link_url=meeting_link_url,
            cancel_url=cancel_url,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_confirmation_email(
    url, attendee_name, attendee_email, date, duration, to, schedule_name, appointment_slug, lang
):
    # send confirmation mail to owner
    try:
        mail = ConfirmationMail(
            f'{url}/1',
            f'{url}/0',
            attendee_name,
            attendee_email,
            date,
            duration,
            schedule_name,
            appointment_slug,
            to=to,
            lang=resolve_locale(lang),
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_new_booking_email(name, email, date, duration, to, schedule_name, lang):
    # send notice mail to owner
    try:
        mail = NewBookingMail(name, email, date, duration, schedule_name, to=to, lang=resolve_locale(lang))
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_booker_cancelled_email(name, email, date, duration, to, schedule_name, lang):
    # send notice mail to owner
    try:
        mail = BookerCancelledMail(name, email, date, duration, schedule_name, to=to, lang=resolve_locale(lang))
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_pending_email(
    owner_name, owner_email, attendee_email, schedule_name, date, duration, to, attachment, lang, cancel_url=None
):
    try:
        mail = PendingRequestMail(
            owner_name=owner_name,
            owner_email=owner_email,
            attendee_email=attendee_email,
            schedule_name=schedule_name,
            date=date,
            duration=duration,
            to=to,
            attachments=[attachment],
            lang=resolve_locale(lang),
            cancel_url=cancel_url,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_cancel_email(
    owner_name,
    owner_email,
    attendee_email,
    schedule_name,
    date,
    duration,
    to,
    attachment,
    lang,
    cancelled_by_attendee=False,
):
    try:
        mail = CancelMail(
            owner_name=owner_name,
            owner_email=owner_email,
            attendee_email=attendee_email,
            schedule_name=schedule_name,
            date=date,
            duration=duration,
            to=to,
            attachments=[attachment],
            lang=resolve_locale(lang),
            cancelled_by_attendee=cancelled_by_attendee,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_rejection_email(owner_name, owner_email, attendee_email, schedule_name, date, duration, to, attachment, lang):
    try:
        mail = RejectionMail(
            owner_name=owner_name,
            owner_email=owner_email,
            attendee_email=attendee_email,
            schedule_name=schedule_name,
            date=date,
            duration=duration,
            to=to,
            attachments=[attachment],
            lang=resolve_locale(lang),
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_zoom_meeting_failed_email(to, appointment_title, lang):
    try:
        mail = ZoomMeetingFailedMail(to=to, appointment_title=appointment_title, lang=resolve_locale(lang))
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.exception('[tasks.emails] An exception has occurred')
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)
