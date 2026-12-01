import logging
import os
import traceback

import sentry_sdk

from appointment.controller.mailer import (
    PendingRequestMail,
    ConfirmationMail,
    InvitationMail,
    ZoomMeetingFailedMail,
    RejectionMail,
    NewBookingMail,
    CancelMail,
    ModifyMail,
    ModifyDecisionMail,
)
from appointment.defines import APP_ENV_DEV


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
            lang=lang,
            meeting_link_url=meeting_link_url,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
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
            lang=lang,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_new_booking_email(name, email, date, duration, to, schedule_name, lang):
    # send notice mail to owner
    try:
        mail = NewBookingMail(name, email, date, duration, schedule_name, to=to, lang=lang)
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_pending_email(owner_name, owner_email, attendee_email, schedule_name, date, duration, to, attachment, lang):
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
            lang=lang,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_cancel_email(owner_name, owner_email, attendee_email, schedule_name, date, duration, to, attachment, lang):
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
            lang=lang,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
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
            lang=lang,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_modify_email(
    confirm_url,
    cancel_url,
    owner_name,
    owner_email,
    schedule_name,
    old_date,
    date,
    duration,
    notes,
    to,
    lang,
):
    # send modification mail to booker, asking them to confirm or cancel
    try:
        mail = ModifyMail(
            confirm_url,
            cancel_url,
            owner_name,
            owner_email,
            schedule_name,
            old_date,
            notes,
            date=date,
            duration=duration,
            to=to,
            lang=lang,
        )
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_modify_decision_email(name, email, date, duration, schedule_name, confirmed, to, lang):
    # send notice mail to owner about the booker's modification decision
    try:
        mail = ModifyDecisionMail(name, email, date, duration, schedule_name, confirmed, to=to, lang=lang)
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)


def send_zoom_meeting_failed_email(to, appointment_title, lang):
    try:
        mail = ZoomMeetingFailedMail(to=to, appointment_title=appointment_title, lang=lang)
        mail.send()
    except Exception as e:
        if os.getenv('APP_ENV') == APP_ENV_DEV:
            logging.error('[tasks.emails] An exception has occurred: ', e)
            traceback.print_exc()
        if os.getenv('SENTRY_DSN'):
            sentry_sdk.capture_exception(e)
