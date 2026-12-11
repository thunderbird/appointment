import os
from pathlib import Path
from shutil import copytree

from dotenv import load_dotenv, find_dotenv
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient
from fastapi import Request
from starlette_context import request_cycle_context

from appointment.exceptions.validation import InvalidTokenException
from defines import TEST_USER_ID, TEST_CALDAV_URL, TEST_CALDAV_USER

# Factory functions
from factory.attendee_factory import make_attendee  # noqa: F401
from factory.appointment_factory import make_appointment  # noqa: F401
from factory.calendar_factory import make_caldav_calendar, make_google_calendar  # noqa: F401
from factory.external_connection_factory import make_external_connections  # noqa: F401
from factory.schedule_factory import make_schedule  # noqa: F401
from factory.slot_factory import make_appointment_slot  # noqa: F401
from factory.subscriber_factory import make_subscriber, make_basic_subscriber, make_pro_subscriber  # noqa: F401

# Load our env
load_dotenv(find_dotenv('.env.test'), override=True)

from appointment.main import server  # noqa: E402
from appointment.database import models, repo, schemas  # noqa: E402
from appointment.dependencies import database, auth, google  # noqa: E402
from appointment.middleware import l10n as localization  # noqa: E402
from appointment.middleware.l10n import L10n  # noqa: E402

# PyCharm likes to set the working directory to backend/test...
# Small hack to fix that automagically
if os.getcwd().endswith('test'):
    os.chdir('../')


def _patch_caldav_connector(monkeypatch):
    """Standard function to patch caldav connector"""

    # Create a mock caldav connector
    class MockCaldavConnector:
        @staticmethod
        def __init__(self, db, redis_instance, url, user, password, subscriber_id, calendar_id):
            """We don't want to initialize a client"""
            pass

        @staticmethod
        def list_calendars(self):
            return [schemas.CalendarConnectionOut(url=TEST_CALDAV_URL, user=TEST_CALDAV_USER)]

        @staticmethod
        def save_event(
            self,
            event,
            attendee,
            organizer,
            organizer_email,
            send_google_notification=False,
            booking_confirmation=False,
        ):
            return event

        @staticmethod
        def delete_event(self, uid, send_updates='none'):
            return True

        @staticmethod
        def delete_events(self, start):
            return True

        @staticmethod
        def test_connection(self):
            return True

    # Patch up the caldav constructor, and list_calendars
    from appointment.controller.calendar import CalDavConnector

    monkeypatch.setattr(CalDavConnector, '__init__', MockCaldavConnector.__init__)
    monkeypatch.setattr(CalDavConnector, 'list_calendars', MockCaldavConnector.list_calendars)
    monkeypatch.setattr(CalDavConnector, 'save_event', MockCaldavConnector.save_event)
    monkeypatch.setattr(CalDavConnector, 'delete_event', MockCaldavConnector.delete_event)
    monkeypatch.setattr(CalDavConnector, 'delete_events', MockCaldavConnector.delete_events)
    monkeypatch.setattr(CalDavConnector, 'test_connection', MockCaldavConnector.test_connection)


def _patch_mailer(monkeypatch):
    """Mocks the base mailer class to not send mail"""

    class MockMailer:
        @staticmethod
        def send(self):
            return

    from appointment.controller.mailer import Mailer

    monkeypatch.setattr(Mailer, 'send', MockMailer.send)


@pytest.fixture()
def with_db():
    database_url = database.get_database_url()
    engine = create_engine(database_url, connect_args={'check_same_thread': False}, poolclass=StaticPool)
    testing_local_session = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    models.Base.metadata.drop_all(bind=engine)
    models.Base.metadata.create_all(bind=engine)

    # Ensure we have a default subscriber
    with testing_local_session() as db:
        subscriber = models.Subscriber(
            username=os.getenv('TEST_USER_EMAIL'),
            email=os.getenv('TEST_USER_EMAIL'),
            name='Test Account',
            level=models.SubscriberLevel.pro,
            short_link_hash='abc1234',
            timezone='America/Vancouver',
        )
        db.add(subscriber)
        db.commit()

        # We should re-work this later
        assert subscriber.id == TEST_USER_ID

    yield testing_local_session

    models.Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def with_client(with_db, monkeypatch):
    def override_get_db():
        db = with_db()
        try:
            yield db
        finally:
            db.close()

    def override_get_subscriber(request: Request):
        if 'authorization' not in request.headers:
            raise InvalidTokenException

        return repo.subscriber.get_by_email(with_db(), os.getenv('TEST_USER_EMAIL'))

    def override_get_google_client():
        return None

    # Patch various classes
    _patch_caldav_connector(monkeypatch)
    _patch_mailer(monkeypatch)

    app = server()

    app.dependency_overrides[database.get_db] = override_get_db
    app.dependency_overrides[auth.get_subscriber] = override_get_subscriber
    app.dependency_overrides[google.get_google_client] = override_get_google_client
    # For now we don't use redis in our tests
    app.dependency_overrides[database.get_redis] = lambda: None

    client = TestClient(app)

    yield client


@pytest.fixture()
def with_test_locales(tmp_path, monkeypatch):
    """Install small test catalogs independently of the deployed translations."""
    catalogs = tmp_path / 'l10n'
    copytree(Path(localization.BASE_PATH) / 'l10n/en', catalogs / 'en')
    main_messages = {
        'de': 'health-ok = German health message\nevent-summary-default = German event title\n',
        'fr': 'invalid-link = French invalid link message\n',
        'it': '',
        'ja': 'invalid-link = Japanese invalid link message\n',
    }
    for locale, messages in main_messages.items():
        catalog = catalogs / locale
        catalog.mkdir()
        (catalog / 'main.ftl').write_text(f'locale = {locale}\n{messages}', encoding='utf-8')
        (catalog / 'email.ftl').write_text(
            'invite-mail-subject = German invitation subject\n' if locale == 'de' else '',
            encoding='utf-8',
        )
    loader = localization._CatalogResourceLoader(str(catalogs / '{locale}'))
    monkeypatch.setattr(localization, '_catalog_loader', loader)
    monkeypatch.setattr(localization, 'SUPPORTED_LOCALES', ['en', *main_messages])


@pytest.fixture()
def with_l10n():
    """Creates a fake starlette_context context with just the l10n function, only needed for unit tests.
    Only supports English for now!
    """
    l10n_plugin = L10n()
    l10n_fn = l10n_plugin.get_fluent_with_header('en')

    with request_cycle_context({'l10n': l10n_fn}):
        yield
