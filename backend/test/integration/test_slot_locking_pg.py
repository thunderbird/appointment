"""PostgreSQL-backed tests for repo.slot.get_for_update() and expire().

The rest of the suite runs on SQLite, which ignores FOR UPDATE entirely.
That blind spot hid a real defect (flagged in review on the hold-expiry
PR): get_for_update() joined-loads Slot.appointment and Slot.attendee
(both lazy='joined', i.e. LEFT OUTER JOIN) and originally added an
unrestricted .with_for_update(). PostgreSQL rejects that — "FOR UPDATE
cannot be applied to the nullable side of an outer join" — so on
PostgreSQL every expiry run with an overdue hold failed at the re-read,
before the remote event could be deleted or the slot expired. The fix
restricts the lock to the slots table, .with_for_update(of=models.Slot),
which PostgreSQL renders as FOR UPDATE OF slots.

These tests run the actual cleanup-path functions — get_for_update(),
and expire(), which re-reads through it — against a throwaway
PostgreSQL database created fresh for each run, mirroring
test_booking_status_migration_pg.py. Skipped unless
APPOINTMENT_TEST_PG_ADMIN_URL points at a PostgreSQL server where the
test may create and drop a scratch database, e.g.
APPOINTMENT_TEST_PG_ADMIN_URL=postgresql+psycopg://user:pass@host:5432/postgres
"""

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from appointment.database import models, repo

ADMIN_URL = os.environ.get('APPOINTMENT_TEST_PG_ADMIN_URL')

pytestmark = pytest.mark.skipif(
    not ADMIN_URL,
    reason='APPOINTMENT_TEST_PG_ADMIN_URL not set; skipping PostgreSQL slot-locking tests',
)

# Only the tables the cleanup path touches (plus their FK closure), so
# the scratch schema stays minimal and fast to build.
_TABLES = [
    models.ExternalConnections.__table__,
    models.Subscriber.__table__,
    models.Calendar.__table__,
    models.Schedule.__table__,
    models.Appointment.__table__,
    models.Attendee.__table__,
    models.Slot.__table__,
]


@contextmanager
def _scratch_database():
    """Create a fresh scratch database, yield its engine, drop the database."""
    db_name = f'appt_lock_test_{uuid.uuid4().hex[:12]}'
    admin_engine = create_engine(ADMIN_URL, isolation_level='AUTOCOMMIT')
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    try:
        # Replace only the database name, preserving any connection
        # options in the admin URL (e.g. sslmode) for the scratch database.
        scratch_url = make_url(ADMIN_URL).set(database=db_name).render_as_string(hide_password=False)
        engine = create_engine(scratch_url)
        models.Base.metadata.create_all(engine, tables=_TABLES)
        yield engine
        engine.dispose()
    finally:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" (FORCE)'))
        admin_engine.dispose()


def _seed_overdue_hold(engine) -> int:
    """Insert the minimal subscriber/calendar/appointment/attendee graph
    plus one undecided hold whose decision window has passed."""
    session = sessionmaker(bind=engine)()
    try:
        subscriber = models.Subscriber(username='locktest', email='owner@example.com', name='Owner')
        session.add(subscriber)
        session.flush()
        calendar = models.Calendar(
            owner_id=subscriber.id,
            provider=models.CalendarProvider.caldav,
            title='Bookings',
            url='https://caldav.example.com/calendars/owner/bookings/',
            user='owner@example.com',
        )
        session.add(calendar)
        session.flush()
        appointment = models.Appointment(calendar_id=calendar.id, title='Hold', duration=30)
        session.add(appointment)
        session.flush()
        attendee = models.Attendee(email='booker@example.com', name='Booker')
        session.add(attendee)
        session.flush()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        slot = models.Slot(
            appointment_id=appointment.id,
            attendee_id=attendee.id,
            subscriber_id=subscriber.id,
            start=now + timedelta(days=1),
            duration=30,
            booking_status=models.BookingStatus.requested,
            booking_expires_at=now - timedelta(hours=1),
            booking_tkn='test-token',
        )
        session.add(slot)
        session.commit()
        return slot.id
    finally:
        session.close()


def test_get_for_update_locks_only_slot_rows_on_postgresql():
    with _scratch_database() as engine:
        slot_id = _seed_overdue_hold(engine)
        statements = []

        @event.listens_for(engine, 'before_cursor_execute')
        def _capture(conn, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        session = sessionmaker(bind=engine)()
        try:
            slot = repo.slot.get_for_update(session, slot_id)
            assert slot is not None
            assert slot.booking_status == models.BookingStatus.requested
            # The joined relations still load; only the lock is restricted.
            assert slot.appointment is not None
            assert slot.attendee is not None
        finally:
            session.close()

        lock_statements = [s for s in statements if 'FOR UPDATE' in s.upper()]
        assert lock_statements, 'get_for_update issued no FOR UPDATE statement'
        assert any('FOR UPDATE OF' in s.upper() for s in lock_statements), (
            f'lock was not restricted to the slots table: {lock_statements}'
        )


def test_expire_cleanup_step_on_postgresql():
    with _scratch_database() as engine:
        slot_id = _seed_overdue_hold(engine)
        session = sessionmaker(bind=engine)()
        try:
            expired = repo.slot.expire(session, slot_id)
            assert expired is not None
            assert expired.booking_status == models.BookingStatus.expired
            assert expired.booking_tkn is None
            assert expired.booking_expires_at is None
            # A decided slot is never transitioned again.
            assert repo.slot.expire(session, slot_id) is None
        finally:
            session.close()
