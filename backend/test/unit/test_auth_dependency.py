import datetime
import os
import uuid
from unittest.mock import patch

import pytest
from freezegun import freeze_time
from unittest import mock
from fastapi import Request
from fastapi.params import Depends as DependsClass
from starlette_context import request_cycle_context


from appointment.controller.apis.oidc_client import OIDCClient
from appointment.controller.auth import signed_url_by_subscriber
from appointment.database import repo
from appointment.database.models import ExternalConnectionType
from appointment.dependencies.auth import (
    get_user_from_token,
    get_subscriber,
    get_admin_subscriber,
    get_subscriber_from_schedule_or_signed_url,
    get_user_from_oidc_token_introspection,
)
from appointment.exceptions.validation import (
    InvalidTokenException,
    InvalidPermissionLevelException,
    InvalidLinkException,
    SubscriptionRequiredException,
)
from appointment.routes.auth import create_access_token
from appointment.l10n import l10n
from appointment.middleware.l10n import L10n


class TestAuthDependency:
    def test_oidc_locale_overrides_browser_and_clearing_it_restores_browser(
        self, with_db, make_pro_subscriber, make_external_connections, monkeypatch, with_test_locales
    ):
        monkeypatch.setenv('AUTH_SCHEME', 'oidc')
        subscriber = make_pro_subscriber()
        make_external_connections(subscriber_id=subscriber.id, type_id='locale-user', type=ExternalConnectionType.oidc)

        cache = {}
        redis = mock.Mock()
        redis.get.side_effect = cache.get
        redis.set.side_effect = lambda key, value, ex: cache.update({key: value})

        def load(token, accept_language=None):
            headers = [(b'accept-language', accept_language.encode())] if accept_language else []
            request = Request({'type': 'http', 'headers': headers})
            browser_fluent = L10n().get_fluent_with_header(accept_language or 'en')
            with with_db() as db, request_cycle_context({'l10n': browser_fluent}):
                effective_language = get_subscriber(request, token, db, redis).language
                return effective_language, request.state.preferred_locale, l10n('locale')

        with patch.object(OIDCClient, 'introspect_token') as introspect:
            introspect.return_value = {'sub': 'locale-user', 'is_subscribed': True, 'locale': 'de-DE'}
            assert load('first-token', 'en-US') == ('de', 'de', 'de')
            assert load('first-token', 'ja') == ('de', 'de', 'de')
            introspect.assert_called_once_with('first-token')

            with with_db() as db:
                assert repo.subscriber.get(db, subscriber.id).language == 'de'

            introspect.return_value = {
                'sub': 'locale-user',
                'is_subscribed': True,
                'exp': (datetime.datetime.now(datetime.UTC) + datetime.timedelta(minutes=5)).timestamp(),
            }
            assert load('unavailable-profile-token', 'fr-FR') == ('de', None, 'fr')
            assert redis.set.call_args.kwargs['ex'] == 30

            introspect.return_value = {'sub': 'locale-user', 'is_subscribed': True, 'locale': None}
            assert load('renewed-token', 'fr-FR, en;q=0.5') == ('fr', None, 'fr')
            assert load('renewed-token', 'it-IT') == ('it', None, 'it')
            assert load('renewed-token') == ('it', None, 'en')

            introspect.return_value = {'sub': 'locale-user', 'is_subscribed': True, 'locale': 'xx'}
            assert load('unsupported-token', 'xx;q=1, ja;q=0.5') == ('ja', None, 'ja')
            assert load('unsupported-token', 'xx') == ('en', None, 'en')

    def test_non_oidc_uses_browser_instead_of_legacy_preference(
        self, with_db, make_pro_subscriber, monkeypatch, with_test_locales
    ):
        monkeypatch.setenv('AUTH_SCHEME', 'password')
        subscriber = make_pro_subscriber()
        token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        with with_db() as db:
            saved = repo.subscriber.get(db, subscriber.id)
            saved.language = 'de'
            db.commit()

        request = Request({'type': 'http', 'headers': [(b'accept-language', b'it-IT')]})
        with with_db() as db:
            assert get_subscriber(request, token, db, None).language == 'it'
            assert request.state.preferred_locale is None

    @pytest.mark.parametrize(
        ('introspection_claim', 'profile_code', 'profile_data', 'expected'),
        [
            ({'locale': 'fr'}, 200, {'sub': 'owner', 'locale': 'de'}, {'locale': 'fr'}),
            ({'locale': None}, 200, {'sub': 'owner', 'locale': 'de'}, {'locale': None}),
            ({}, 200, {'sub': 'owner', 'locale': 'ja'}, {'locale': 'ja'}),
            ({}, 200, {'sub': 'owner'}, {'locale': None}),
            ({}, 200, {'sub': 'someone-else', 'locale': 'ja'}, {}),
            ({}, 503, {'sub': 'owner', 'locale': 'ja'}, {}),
        ],
    )
    def test_oidc_client_uses_verified_profile_when_introspection_omits_locale(
        self, monkeypatch, introspection_claim, profile_code, profile_data, expected
    ):
        realm = 'https://auth.example/realms/tbpro/protocol/openid-connect'
        monkeypatch.setenv('OIDC_TOKEN_INTROSPECTION_URL', f'{realm}/token/introspect')

        client = OIDCClient()
        monkeypatch.setattr(
            client.client,
            'introspect_token',
            mock.Mock(return_value=mock.Mock(json=lambda: {'active': True, 'sub': 'owner', **introspection_claim})),
        )
        profile = mock.Mock(status_code=profile_code, json=lambda: profile_data)
        with patch('appointment.controller.apis.oidc_client.get', return_value=profile) as get_profile:
            assert client.introspect_token('access-token') == {'active': True, 'sub': 'owner', **expected}

        if 'locale' in introspection_claim:
            get_profile.assert_not_called()
        else:
            get_profile.assert_called_once_with(
                f'{realm}/userinfo', headers={'Authorization': 'Bearer access-token'}, timeout=3, allow_redirects=False
            )

    def test_get_user_from_oidc_token_introspection(
        self, with_db, make_pro_subscriber, make_external_connections, monkeypatch
    ):
        # uuid works well for a random string
        oidc_id = uuid.uuid4().hex
        access_token = uuid.uuid4().hex
        subscriber = make_pro_subscriber()
        make_external_connections(subscriber_id=subscriber.id, type_id=oidc_id, type=ExternalConnectionType.oidc)

        with patch('appointment.controller.apis.oidc_client.OIDCClient.introspect_token') as introspect_token_mock:
            # Test that invalid token raises if introspect_token returns None
            introspect_token_mock.return_value = None

            with with_db() as db:
                with pytest.raises(InvalidTokenException):
                    get_user_from_oidc_token_introspection(db, access_token, None)

            # Reset call amount
            introspect_token_mock.reset_mock()

            # Return some fake token data
            introspect_token_mock.return_value = {
                'sub': oidc_id,
                'is_subscribed': True,
                'username': subscriber.username,
                'email': subscriber.email,
                'locale': None,
                'exp': (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).timestamp(),
            }

            # Mock this redis request
            def redis_mock_get(key, default=None):
                return None

            def redis_mock_set(key, ex, **kwargs):
                assert str(ex) == os.getenv('REDIS_OIDC_TOKEN_INTROSPECT_EXPIRE_SECONDS')

            redis_mock = mock.MagicMock()
            monkeypatch.setattr(redis_mock, 'get', redis_mock_get)
            monkeypatch.setattr(redis_mock, 'set', redis_mock_set)

            # Test a successful return
            with with_db() as db:
                token_subscriber = get_user_from_oidc_token_introspection(db, access_token, redis_mock)
                introspect_token_mock.assert_called_once_with(access_token)
                assert token_subscriber is not None
                assert subscriber.id == token_subscriber.id

            # Reset call amount
            introspect_token_mock.reset_mock()

            # Adjust the max ttl to 1 day
            monkeypatch.setenv('REDIS_OIDC_TOKEN_INTROSPECT_EXPIRE_SECONDS', '86400')

            def redis_mock_set_new(key, ex, **kwargs):
                # Since the token expires in less time than the max cache it should be about an hour instead of the day
                # Exact value may differ due to execution time...
                assert ex < int(os.environ['REDIS_OIDC_TOKEN_INTROSPECT_EXPIRE_SECONDS'])

            monkeypatch.setattr(redis_mock, 'set', redis_mock_set_new)

            # Test a successful return
            with with_db() as db:
                token_subscriber = get_user_from_oidc_token_introspection(db, access_token, redis_mock)
                introspect_token_mock.assert_called_once_with(access_token)
                assert token_subscriber is not None
                assert subscriber.id == token_subscriber.id

    def test_get_user_from_token(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        access_token_expires = datetime.timedelta(minutes=float(os.getenv('JWT_EXPIRE_IN_MINS')))

        # Ensure we don't have a minimum_valid_iat_time, that test comes later.
        assert subscriber.minimum_valid_iat_time is None

        # Create the access token and test it
        with freeze_time('Jan 9th 2024'):
            access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'}, expires_delta=access_token_expires)

            assert access_token

            with with_db() as db:
                subscriber_from_token = get_user_from_token(db, access_token)

            assert subscriber_from_token
            assert subscriber_from_token.id == subscriber.id
            assert subscriber_from_token.email == subscriber.email

        # The access token should still be valid the next day
        with freeze_time('Jan 10th 2024'):
            with with_db() as db:
                subscriber_from_token = get_user_from_token(db, access_token)

            assert subscriber_from_token
            assert subscriber_from_token.id == subscriber.id
            assert subscriber_from_token.email == subscriber.email

        # Pick a time outside the token expiry window, and ensure it breaks
        with freeze_time('Feb 1st 2024'):
            with with_db() as db:
                # Internally raises ExpiredSignatureError, but we catch it and send a HTTPException instead.
                with pytest.raises(InvalidTokenException):
                    get_user_from_token(db, access_token)

        # Update the subscriber to have a minimum_valid_iat_time
        with freeze_time('Jan 10th 2024'):
            with with_db() as db:
                # We need to pull down the subscriber in this db session, otherwise we can't save it.
                subscriber = repo.subscriber.get(db, subscriber.id)
                subscriber.minimum_valid_iat_time = datetime.datetime.now(datetime.UTC)
                db.add(subscriber)
                db.commit()

        # Now the access token should be invalid
        with freeze_time('Jan 9th 2024'):
            with with_db() as db:
                # Internally raises ExpiredSignatureError, but we catch it and send a HTTPException instead.
                with pytest.raises(InvalidTokenException):
                    get_user_from_token(db, access_token)

    def test_get_subscriber(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        # Create a dummy request, not needed for this test
        request = mock.MagicMock(headers={})

        with with_db() as db:
            retrieved_subscriber = get_subscriber(request, access_token, db)

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email

    def test_get_subscriber_with_invalid_token(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        # Create a dummy request, not needed for this test
        request = mock.MagicMock(headers={})

        with with_db() as db:
            with pytest.raises(InvalidTokenException):
                # Use a nonsense value, like the subscriber id!
                get_subscriber(request, subscriber.id, db)

    @pytest.mark.parametrize('auth_scheme', ['oidc', 'password'])
    def test_get_subscriber_rejects_a_valid_token_for_an_unknown_subscriber(self, with_db, monkeypatch, auth_scheme):
        monkeypatch.setenv('AUTH_SCHEME', auth_scheme)
        token = create_access_token(data={'sub': 'uid-123456'})
        request = Request({'type': 'http', 'headers': []})
        with (
            patch.object(
                OIDCClient, 'introspect_token', return_value={'sub': 'no-associated-account', 'is_subscribed': True}
            ),
            with_db() as db,
            pytest.raises(InvalidTokenException),
        ):
            get_subscriber(request, token, db, None)

    @pytest.mark.parametrize(
        'claims',
        [
            {'is_subscribed': False},
            # A missing claim counts as not subscribed
            {},
            # Only a JSON boolean counts, Keycloak maps the legacy attribute values to false on its own
            {'is_subscribed': 'true'},
            {'is_subscribed': 'yes'},
            {'is_subscribed': 1},
        ],
    )
    def test_get_user_from_oidc_token_introspection_requires_subscription(
        self, with_db, with_l10n, make_pro_subscriber, make_external_connections, claims
    ):
        """A valid token for a user without access is refused, and the refusal is not cached."""
        oidc_id = uuid.uuid4().hex
        access_token = uuid.uuid4().hex
        subscriber = make_pro_subscriber()
        make_external_connections(subscriber_id=subscriber.id, type_id=oidc_id, type=ExternalConnectionType.oidc)

        redis_mock = mock.MagicMock()
        redis_mock.get.return_value = None

        with patch('appointment.controller.apis.oidc_client.OIDCClient.introspect_token') as introspect_token_mock:
            introspect_token_mock.return_value = {
                'sub': oidc_id,
                'email': subscriber.email,
                'exp': (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).timestamp(),
                **claims,
            }

            with with_db() as db:
                with pytest.raises(SubscriptionRequiredException) as ex:
                    get_user_from_oidc_token_introspection(db, access_token, redis_mock)

        assert ex.value.status_code == 403
        assert ex.value.detail['id'] == 'SUBSCRIPTION_REQUIRED'
        redis_mock.set.assert_not_called()

        # Their public booking pages go offline until they're let back in
        with patch('appointment.controller.apis.oidc_client.OIDCClient.introspect_token') as introspect_token_mock:
            with with_db() as db:
                assert repo.subscriber.get(db, subscriber.id).has_lost_access

                introspect_token_mock.return_value = {'sub': oidc_id, 'is_subscribed': True}
                get_user_from_oidc_token_introspection(db, access_token, redis_mock)
                assert not repo.subscriber.get(db, subscriber.id).has_lost_access

    def test_cached_subscription_cannot_undo_sweep(
        self, with_db, with_l10n, make_pro_subscriber, make_external_connections
    ):
        oidc_id = uuid.uuid4().hex
        token = uuid.uuid4().hex
        subscriber = make_pro_subscriber()
        make_external_connections(subscriber_id=subscriber.id, type_id=oidc_id, type=ExternalConnectionType.oidc)
        redis = mock.MagicMock()
        redis.get.return_value = None
        subscribed = {'sub': oidc_id, 'is_subscribed': True}

        with patch.object(OIDCClient, 'introspect_token', side_effect=[subscribed, None, subscribed]), with_db() as db:
            get_user_from_oidc_token_introspection(db, token, redis)
            redis.get.return_value = redis.set.call_args.kwargs['value']
            repo.subscriber.mark_access_lost_by_oidc_ids(db, [oidc_id])

            with pytest.raises(InvalidTokenException):
                get_user_from_oidc_token_introspection(db, token, redis)
            assert repo.subscriber.get(db, subscriber.id).has_lost_access

            restored = get_user_from_oidc_token_introspection(db, token, redis)
            assert not restored.has_lost_access

    def test_get_subscriber_handles_depends_object_for_redis(
        self, with_db, with_l10n, make_pro_subscriber, make_external_connections, monkeypatch
    ):
        """Test that get_subscriber gracefully handles when redis_instance is a Depends object."""

        saved_scheme = os.environ.get('AUTH_SCHEME', 'password')
        os.environ['AUTH_SCHEME'] = 'oidc'

        try:
            subscriber = make_pro_subscriber()
            oidc_id = uuid.uuid4().hex
            access_token = uuid.uuid4().hex

            make_external_connections(subscriber_id=subscriber.id, type_id=oidc_id, type=ExternalConnectionType.oidc)

            request = mock.MagicMock(headers={})

            with patch('appointment.controller.apis.oidc_client.OIDCClient.introspect_token') as introspect_mock:
                introspect_mock.return_value = {
                    'sub': oidc_id,
                    'is_subscribed': True,
                    'username': subscriber.username,
                    'email': subscriber.email,
                }

                with with_db() as db:
                    # Pass a Depends object as redis_instance (simulating direct call without DI resolution)
                    depends_obj = DependsClass(lambda: None)
                    retrieved_subscriber = get_subscriber(request, access_token, db, depends_obj)

                    # Should succeed by treating Depends as None and falling back to OIDC introspection
                    assert retrieved_subscriber is not None
                    assert retrieved_subscriber.id == subscriber.id
                    introspect_mock.assert_called_once_with(access_token)
        finally:
            os.environ['AUTH_SCHEME'] = saved_scheme

    def test_get_admin_subscriber(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        # Create a dummy request, not needed for this test
        request = mock.MagicMock(headers={})

        os.environ['APP_ADMIN_ALLOW_LIST'] = subscriber.email

        with with_db() as db:
            retrieved_subscriber = get_admin_subscriber(get_subscriber(request, access_token, db))

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email

    def test_get_admin_subscriber_fails_with_no_allow_list(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()
        access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        # Create a dummy request, not needed for this test
        request = mock.MagicMock(headers={})

        os.environ['APP_ADMIN_ALLOW_LIST'] = ''

        with with_db() as db:
            with pytest.raises(InvalidPermissionLevelException):
                get_admin_subscriber(get_subscriber(request, access_token, db))

    def test_get_admin_subscriber_fails_not_in_allow_list(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber(email='cool-beans@example.org')
        access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        # Create a dummy request, not needed for this test
        request = mock.MagicMock(headers={})

        os.environ['APP_ADMIN_ALLOW_LIST'] = '@notexample.org'

        with with_db() as db:
            with pytest.raises(InvalidPermissionLevelException):
                get_admin_subscriber(get_subscriber(request, access_token, db))

    def test_get_admin_subscriber_rejects_domain_suffix_spoofing(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber(email='attacker@evilexample.org')
        access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        request = mock.MagicMock(headers={})

        os.environ['APP_ADMIN_ALLOW_LIST'] = 'example.org'

        with with_db() as db:
            with pytest.raises(InvalidPermissionLevelException):
                get_admin_subscriber(get_subscriber(request, access_token, db))

    def test_get_admin_subscriber_rejects_local_part_prefix_spoofing(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber(email='evilceo@thundermail.com')
        access_token = create_access_token(data={'sub': f'uid-{subscriber.id}'})
        request = mock.MagicMock(headers={})

        os.environ['APP_ADMIN_ALLOW_LIST'] = 'ceo@thundermail.com'

        with with_db() as db:
            with pytest.raises(InvalidPermissionLevelException):
                get_admin_subscriber(get_subscriber(request, access_token, db))

    def test_get_subscriber_from_schedule_or_signed_url_with_signed_url(self, with_db, with_l10n, make_pro_subscriber):
        subscriber = make_pro_subscriber()

        with with_db() as db:
            signed_url = signed_url_by_subscriber(subscriber)
            retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(signed_url, db)

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email

    def test_get_subscriber_from_schedule_or_signed_url_with_schedule_slug_using_short_url(
        self, with_db, with_l10n, make_pro_subscriber, make_schedule, make_caldav_calendar
    ):
        subscriber = make_pro_subscriber()
        calendar = make_caldav_calendar(subscriber_id=subscriber.id)
        schedule = make_schedule(calendar_id=calendar.id)

        with with_db() as db:
            url = f'https://apmt.day/{subscriber.username}/{schedule.slug}/'
            retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(url, db)

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email

    def test_get_subscriber_from_schedule_or_signed_url_without_schedule_slug_using_short_url(
        self, with_db, with_l10n, make_pro_subscriber, make_schedule, make_caldav_calendar
    ):
        subscriber = make_pro_subscriber()
        calendar = make_caldav_calendar(subscriber_id=subscriber.id)
        schedule = make_schedule(calendar_id=calendar.id, slug='the-schedule')

        with with_db() as db:
            url = f'https://apmt.day/{subscriber.username}/'

            # Since we have a schedule slug this will error out
            with pytest.raises(InvalidLinkException):
                retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(url, db)

            schedule.slug = None
            db.add(schedule)
            db.commit()

            # Now that we don't have a schedule slug, this will succeed.
            retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(url, db)

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email

    def test_get_subscriber_from_schedule_or_signed_url_with_schedule_slug(
        self, with_db, with_l10n, make_pro_subscriber, make_schedule, make_caldav_calendar
    ):
        subscriber = make_pro_subscriber()
        calendar = make_caldav_calendar(subscriber_id=subscriber.id)
        schedule = make_schedule(calendar_id=calendar.id)

        with with_db() as db:
            url = f'https://apmt.day/user/{subscriber.username}/{schedule.slug}/'
            retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(url, db)

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email

    def test_get_subscriber_from_schedule_or_signed_url_without_schedule_slug(
        self, with_db, with_l10n, make_pro_subscriber, make_schedule, make_caldav_calendar
    ):
        subscriber = make_pro_subscriber()
        calendar = make_caldav_calendar(subscriber_id=subscriber.id)
        schedule = make_schedule(calendar_id=calendar.id, slug='the-schedule-2')

        with with_db() as db:
            url = f'https://apmt.day/user/{subscriber.username}/'

            # Since we have a schedule slug this will error out
            with pytest.raises(InvalidLinkException):
                retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(url, db)

            schedule.slug = None
            db.add(schedule)
            db.commit()

            # Now that we don't have a schedule slug, this will succeed.
            retrieved_subscriber = get_subscriber_from_schedule_or_signed_url(url, db)

        assert retrieved_subscriber.id == subscriber.id
        assert retrieved_subscriber.email == subscriber.email
