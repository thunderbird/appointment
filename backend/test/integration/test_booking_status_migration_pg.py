"""PostgreSQL-backed test for the `expired` booking-status migration.

The rest of the suite runs on SQLite, where SQLAlchemy enums are stored
as VARCHAR + CHECK. That blind spot shipped a real defect: the original
migration body extended the enum via op.alter_column with an unnamed
sa.Enum, which SQLAlchemy refuses to compile for PostgreSQL
("PostgreSQL Enum type requires a name") because the live column is the
native `bookingstatus` enum type. update-db crash-looped on the first
real deployment; SQLite never noticed.

This test runs the actual migration step (the expiry migration's
down_revision -> the migration itself) against a throwaway PostgreSQL
database whose pre-state mirrors production: a native `bookingstatus`
enum with the pre-existing labels, a minimal `slots` table using it,
and alembic_version stamped at the previous revision. It then asserts
the `expired` label exists in pg_enum and that a slot row can carry it.

Skipped unless APPOINTMENT_TEST_PG_ADMIN_URL points at a PostgreSQL
server where the test may create and drop a scratch database, e.g.
APPOINTMENT_TEST_PG_ADMIN_URL=postgresql+psycopg://user:pass@host:5432/postgres
"""

import importlib.util
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ADMIN_URL = os.environ.get('APPOINTMENT_TEST_PG_ADMIN_URL')

pytestmark = pytest.mark.skipif(
    not ADMIN_URL,
    reason='APPOINTMENT_TEST_PG_ADMIN_URL not set; skipping PostgreSQL migration test',
)

PRE_EXISTING_LABELS = ('none', 'requested', 'booked', 'declined', 'cancelled', 'modified')


def _package_dir():
    import appointment

    # The appointment package is a namespace package in some installs
    # (__file__ is None); __path__[0] always names its directory.
    return Path(next(iter(appointment.__path__)))


def _expiry_migration_module():
    """Load the add-expired migration module to learn its revision ids,
    so this test does not hardcode them."""
    versions_dir = _package_dir() / 'migrations' / 'versions'
    for path in sorted(versions_dir.glob('*add_expired_to_booking_status.py')):
        spec = importlib.util.spec_from_file_location('expiry_migration', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    raise AssertionError('add_expired_to_booking_status migration not found')


def _alembic_ini(tmp_path, migrations_dir):
    """Write a minimal alembic.ini pointing at the repo's migrations."""
    ini = tmp_path / 'alembic.ini'
    ini.write_text(
        '[alembic]\n'
        f'script_location = {migrations_dir}\n'
        '[post_write_hooks]\n'
        '[loggers]\nkeys = root,sqlalchemy,alembic\n'
        '[handlers]\nkeys = console\n'
        '[formatters]\nkeys = generic\n'
        '[logger_root]\nlevel = WARN\nhandlers = console\n'
        '[logger_sqlalchemy]\nlevel = WARN\nhandlers =\nqualname = sqlalchemy.engine\n'
        '[logger_alembic]\nlevel = INFO\nhandlers =\nqualname = alembic\n'
        '[handler_console]\nclass = StreamHandler\nargs = (sys.stderr,)\nlevel = NOTSET\nformatter = generic\n'
        '[formatter_generic]\nformat = %(levelname)-5.5s [%(name)s] %(message)s\ndatefmt = %H:%M:%S\n'
    )
    return ini


def test_expired_booking_status_migration_on_postgresql(tmp_path):
    migration = _expiry_migration_module()
    migrations_dir = _package_dir() / 'migrations'

    db_name = f'appt_mig_test_{uuid.uuid4().hex[:12]}'
    admin_engine = create_engine(ADMIN_URL, isolation_level='AUTOCOMMIT')
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{db_name}"'))
    try:
        # Replace only the database name, preserving any connection
        # options in the admin URL (e.g. sslmode) for the scratch database.
        scratch_url = make_url(ADMIN_URL).set(database=db_name).render_as_string(hide_password=False)
        engine = create_engine(scratch_url)
        with engine.begin() as conn:
            labels = ', '.join(f"'{label}'" for label in PRE_EXISTING_LABELS)
            conn.execute(text(f'CREATE TYPE bookingstatus AS ENUM ({labels})'))
            conn.execute(text('CREATE TABLE slots (id SERIAL PRIMARY KEY, booking_status bookingstatus)'))
            conn.execute(text('CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)'))
            conn.execute(
                text('INSERT INTO alembic_version (version_num) VALUES (:rev)'),
                {'rev': migration.down_revision},
            )
        engine.dispose()

        ini = _alembic_ini(tmp_path, migrations_dir)
        env = dict(os.environ)
        env['DATABASE_URL'] = scratch_url
        env['DATABASE_ENGINE'] = 'postgresql'
        # Alembic loads every migration module to build the revision graph,
        # and some legacy migrations import via the pre-restructure
        # `database.*` path; make sure both the package's parent and the
        # package directory itself are importable in the subprocess.
        package_dir = _package_dir()
        pythonpath = [str(package_dir.parent), str(package_dir)]
        if env.get('PYTHONPATH'):
            pythonpath.append(env['PYTHONPATH'])
        env['PYTHONPATH'] = os.pathsep.join(pythonpath)
        result = subprocess.run(
            [sys.executable, '-m', 'alembic', '-c', str(ini), 'upgrade', 'head'],
            capture_output=True,
            text=True,
            env=env,
            timeout=180,
        )
        assert result.returncode == 0, f'alembic upgrade failed:\n{result.stdout}\n{result.stderr}'

        engine = create_engine(scratch_url)
        with engine.begin() as conn:
            labels = set(
                conn.execute(
                    text(
                        'SELECT enumlabel FROM pg_enum '
                        'JOIN pg_type ON pg_enum.enumtypid = pg_type.oid '
                        "WHERE pg_type.typname = 'bookingstatus'"
                    )
                ).scalars()
            )
            assert 'expired' in labels
            assert set(PRE_EXISTING_LABELS) <= labels

            conn.execute(text("INSERT INTO slots (booking_status) VALUES ('expired')"))
            stored = conn.execute(text('SELECT booking_status FROM slots')).scalar()
            assert stored == 'expired'

            version = conn.execute(text('SELECT version_num FROM alembic_version')).scalar()
            assert version == migration.revision
        engine.dispose()
    finally:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db_name}" (FORCE)'))
        admin_engine.dispose()
