"""Module: repo.subscriber

Repository providing CRUD functions for subscriber database models.
"""

import datetime
import secrets
import os

from sqlalchemy import select, update as sql_update
from sqlalchemy.orm import Session
from .. import models, schemas
from ... import utils
from ...controller.auth import sign_url
from ...defines import get_long_base_sign_url


def get(db: Session, subscriber_id: int) -> models.Subscriber | None:
    """retrieve subscriber by id"""
    return db.get(models.Subscriber, subscriber_id)


def get_by_email(db: Session, email: str) -> models.Subscriber | None:
    """retrieve subscriber by email"""
    return db.query(models.Subscriber).filter(models.Subscriber.email == email.lower()).first()


def get_by_username(db: Session, username: str):
    """retrieve subscriber by username"""
    return db.query(models.Subscriber).filter(models.Subscriber.username == username).first()


def get_by_appointment(db: Session, appointment_id: int):
    """retrieve appointment by subscriber username and appointment slug (public)"""
    if appointment_id:
        return (
            db.query(models.Subscriber)
            .join(models.Calendar)
            .join(models.Appointment)
            .filter(models.Appointment.id == appointment_id)
            .first()
        )
    return None


def get_by_google_state(db: Session, state: str):
    """retrieve subscriber by google state, you'll have to manually check the google_state_expire_at!"""
    if state is None:
        return None
    return db.query(models.Subscriber).filter(models.Subscriber.google_state == state).first()


def create(db: Session, subscriber: schemas.SubscriberBase):
    """create new subscriber"""
    data = subscriber.model_dump()

    data['email'] = data.get('email').lower()
    if data.get('secondary_email'):
        data['secondary_email'] = data.secondary_email.lower()

    # Filter incoming data to just the available model columns
    columns = models.Subscriber().get_columns()
    data = {k: v for k, v in data.items() if k in columns}
    # Generate a short link hash on subscriber create
    data['short_link_hash'] = secrets.token_hex(32)

    db_subscriber = models.Subscriber(**data)
    db.add(db_subscriber)
    db.commit()
    db.refresh(db_subscriber)
    return db_subscriber


def update(db: Session, data: schemas.SubscriberIn, subscriber_id: int):
    """update all subscriber attributes, they can edit themselves"""
    db_subscriber = get(db, subscriber_id)
    for key, value in data:
        if (key == 'email' or key == 'secondary_email') and value is not None:
            value = value.lower()

        if value is not None:
            setattr(db_subscriber, key, value)
    db.commit()
    db.refresh(db_subscriber)
    return db_subscriber


def disable(db: Session, subscriber: models.Subscriber):
    """Disable a given subscriber"""
    # mark subscriber deleted = disable them
    subscriber.time_deleted = datetime.datetime.now(datetime.UTC)
    # invalidate session
    subscriber.minimum_valid_iat_time = datetime.datetime.now(datetime.UTC)
    db.add(subscriber)
    db.commit()
    db.refresh(subscriber)
    return subscriber


def mark_access_lost(db: Session, subscriber: models.Subscriber):
    """Remember the time user becomes deactivated or unsubscribed."""
    if subscriber.has_lost_access:
        return subscriber
    subscriber.time_access_lost = datetime.datetime.now(datetime.UTC)
    db.add(subscriber)
    db.commit()
    return subscriber


def mark_access_lost_by_oidc_ids(db: Session, oidc_ids: list[str]) -> int:
    """Given a list of OIDC user IDs, mark them as having lost access.
    Ids we don't know, and subscribers who are already marked, are skipped.
    Returns how many were newly marked."""
    if not oidc_ids:
        return 0

    owner_ids = (
        select(models.ExternalConnections.owner_id)
        .where(models.ExternalConnections.type == models.ExternalConnectionType.oidc)
        .where(models.ExternalConnections.type_id.in_(oidc_ids))
    )
    result = db.execute(
        sql_update(models.Subscriber)
        .where(models.Subscriber.time_access_lost.is_(None))
        .where(models.Subscriber.id.in_(owner_ids))
        .values(time_access_lost=datetime.datetime.now(datetime.UTC))
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return result.rowcount


def lost_access_by_oidc_id(db: Session) -> dict[str, datetime.datetime]:
    """Snapshot the access losses that a sweep can safely clear."""
    return dict(
        db.execute(
            select(models.ExternalConnections.type_id, models.Subscriber.time_access_lost)
            .join(models.Subscriber, models.Subscriber.id == models.ExternalConnections.owner_id)
            .where(models.ExternalConnections.type == models.ExternalConnectionType.oidc)
            .where(models.ExternalConnections.type_id.is_not(None))
            .where(models.Subscriber.time_access_lost.is_not(None))
        ).all()
    )


def restore_access_if_unchanged(db: Session, oidc_id: str, lost_at: datetime.datetime) -> int:
    """Leave a newer loss of access intact if it occurred during the sweep."""
    owner_ids = (
        select(models.ExternalConnections.owner_id)
        .where(models.ExternalConnections.type == models.ExternalConnectionType.oidc)
        .where(models.ExternalConnections.type_id == oidc_id)
    )
    result = db.execute(
        sql_update(models.Subscriber)
        .where(models.Subscriber.id.in_(owner_ids))
        .where(models.Subscriber.time_access_lost == lost_at)
        .values(time_access_lost=None)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return result.rowcount


def mark_access_restored(db: Session, subscriber: models.Subscriber):
    """The subscriber may use the service again."""
    if not subscriber.has_lost_access:
        return subscriber
    subscriber.time_access_lost = None
    db.add(subscriber)
    db.commit()
    return subscriber


def enable(db: Session, subscriber: models.Subscriber):
    """Enable a given subscriber"""
    # mark subscriber deleted = disable them
    subscriber.time_deleted = None
    # refresh session
    subscriber.minimum_valid_iat_time = datetime.datetime.now(datetime.UTC)
    db.add(subscriber)
    db.commit()
    db.refresh(subscriber)
    return subscriber


def hard_delete(db: Session, subscriber: models.Subscriber):
    """Delete a given subscriber by actually removing their record"""
    db.delete(subscriber)
    db.commit()
    return True


def get_connections_limit(db: Session, subscriber_id: int):
    """return the number of allowed connections for given subscriber or -1 for unlimited connections"""
    # db_subscriber = get(db, subscriber_id)
    # mapping = {
    #     models.SubscriberLevel.basic: int(os.getenv("TIER_BASIC_CALENDAR_LIMIT")),
    #     models.SubscriberLevel.plus: int(os.getenv("TIER_PLUS_CALENDAR_LIMIT")),
    #     models.SubscriberLevel.pro: int(os.getenv("TIER_PRO_CALENDAR_LIMIT")),
    #     models.SubscriberLevel.admin: -1,
    # }
    # return mapping[db_subscriber.level]

    # No limit right now!
    return -1


def verify_link(db: Session, url: str):
    """Check if a given url is a valid signed subscriber profile link
    Return subscriber if valid.
    """

    if os.getenv('SHORT_BASE_URL'):
        # If the url is a short url, we need to reconstruct the long url
        # otherwise it will fail the signature check as we always sign with the long url
        url = url.replace(os.getenv('SHORT_BASE_URL'), get_long_base_sign_url())

    username, signature, clean_url = utils.retrieve_user_url_data(url)

    subscriber = get_by_username(db, username)
    if not subscriber:
        return False

    clean_url_with_short_link = clean_url + f'{subscriber.short_link_hash}'
    signed_signature = sign_url(clean_url_with_short_link)

    # Verify the signature matches the incoming one
    if signed_signature == signature:
        return subscriber
    return False
