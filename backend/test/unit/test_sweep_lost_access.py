from unittest.mock import Mock, patch

import pytest
import requests

from appointment.controller.apis import keycloak_admin_client
from appointment.controller.apis.keycloak_admin_client import KeycloakAdminClient, KeycloakAdminError, has_lost_access
from appointment.database import models, repo
from appointment.routes.commands import sweep_access

INTROSPECTION_URL = 'https://auth.example.test/realms/tbpro/protocol/openid-connect/token/introspect'


def response(status_code=200, json=None):
    mock = Mock(status_code=status_code)
    mock.json.return_value = json
    mock.raise_for_status.side_effect = requests.HTTPError(str(status_code)) if status_code >= 400 else None
    return mock


@pytest.fixture
def keycloak(monkeypatch):
    """A Keycloak that answers every search with the given users, whatever was searched for."""
    monkeypatch.setenv('OIDC_TOKEN_INTROSPECTION_URL', INTROSPECTION_URL)

    with (
        patch.object(keycloak_admin_client.requests, 'post') as post,
        patch.object(keycloak_admin_client.requests, 'get') as get,
    ):
        post.return_value = response(json={'access_token': 'service-token'})
        get.return_value = response(json=[])
        yield Mock(post=post, get=get)


@pytest.mark.parametrize(
    'user,expected',
    [
        ({'enabled': False, 'attributes': {'is_subscribed': ['true']}}, True),
        ({'enabled': True, 'attributes': {'is_subscribed': ['false']}}, True),
        ({'enabled': True, 'attributes': {'is_subscribed': ['no']}}, True),
        ({'enabled': True, 'attributes': {'is_subscribed': ['true']}}, False),
        # Not yet rewritten by Accounts, they may well be subscribed
        ({'enabled': True, 'attributes': {'is_subscribed': ['yes']}}, False),
        ({'enabled': True, 'attributes': {}}, False),
        ({'enabled': True}, False),
        ({}, False),
    ],
)
def test_has_lost_access_needs_a_definite_answer(user, expected):
    assert has_lost_access(user) is expected


class TestKeycloakAdminClient:
    def test_urls_are_derived_from_the_introspection_url(self, keycloak):
        client = KeycloakAdminClient()
        assert client.token_url == 'https://auth.example.test/realms/tbpro/protocol/openid-connect/token'
        assert client.users_url == 'https://auth.example.test/admin/realms/tbpro/users'

    def test_needs_a_keycloak_introspection_url(self, keycloak, monkeypatch):
        monkeypatch.setenv('OIDC_TOKEN_INTROSPECTION_URL', 'https://auth.example.test/introspect')
        with pytest.raises(KeycloakAdminError):
            KeycloakAdminClient()

    def test_reads_every_page_of_every_search(self, keycloak, monkeypatch):
        monkeypatch.setattr(keycloak_admin_client, 'PAGE_SIZE', 2)
        disabled = [{'id': f'disabled-{i}', 'enabled': False} for i in range(3)]
        unsubscribed = [{'id': 'unsubscribed', 'enabled': True, 'attributes': {'is_subscribed': ['false']}}]

        def get(url, params, **kwargs):
            users = {'enabled': disabled, 'q': unsubscribed if params.get('q') == 'is_subscribed:false' else []}
            found = users['enabled'] if 'enabled' in params else users['q']
            return response(json=found[params['first'] : params['first'] + params['max']])

        keycloak.get.side_effect = get

        pages = list(KeycloakAdminClient().iter_lost_access_user_ids())

        assert pages == [['disabled-0', 'disabled-1'], ['disabled-2'], ['unsubscribed']]
        assert keycloak.get.call_args.kwargs['headers'] == {'Authorization': 'Bearer service-token'}
        keycloak.post.assert_called_once()

    def test_a_server_that_ignores_the_search_does_not_report_everyone(self, keycloak):
        """Older or misbehaving servers answer an unknown search parameter with all of their users."""
        keycloak.get.return_value = response(
            json=[
                {'id': 'subscribed', 'enabled': True, 'attributes': {'is_subscribed': ['true']}},
                {'id': 'unknown', 'enabled': True},
                {'id': 'unsubscribed', 'enabled': True, 'attributes': {'is_subscribed': ['false']}},
            ]
        )

        ids = {oidc_id for page in KeycloakAdminClient().iter_lost_access_user_ids() for oidc_id in page}

        assert ids == {'unsubscribed'}

    @pytest.mark.parametrize(
        'enabled,values,expected',
        [
            (True, ['true'], True),
            (False, ['true'], False),
            (True, ['false'], False),
            (True, ['yes'], False),
            (True, ['true', 'false'], False),
            (True, None, False),
        ],
    )
    def test_only_explicit_access_restores_a_user(self, keycloak, enabled, values, expected):
        attributes = {'is_subscribed': values} if values else {}
        keycloak.get.return_value = response(json={'id': 'owner', 'enabled': enabled, 'attributes': attributes})
        client = KeycloakAdminClient()
        assert client.has_access('owner') is expected
        assert keycloak.get.call_args.args[0] == f'{client.users_url}/owner'

    def test_missing_user_stays_offline_but_missing_search_endpoint_is_an_error(self, keycloak):
        keycloak.get.return_value = response(404)
        client = KeycloakAdminClient()
        assert not client.has_access('missing')
        with pytest.raises(KeycloakAdminError):
            list(client.iter_lost_access_user_ids())

    @pytest.mark.parametrize('answer', [response(503), response(json={'id': 'someone-else'})])
    def test_failed_lookup_is_reported(self, keycloak, answer):
        keycloak.get.return_value = answer
        with pytest.raises(KeycloakAdminError):
            KeycloakAdminClient().has_access('owner')

    def test_renews_an_expired_service_token_once(self, keycloak):
        keycloak.get.side_effect = [response(401), response(json=[]), response(json=[]), response(json=[])]

        assert list(KeycloakAdminClient().iter_lost_access_user_ids()) == []
        assert keycloak.post.call_count == 2

    @pytest.mark.parametrize('answer', [response(403), response(json={'error': 'nope'})])
    def test_a_failed_search_is_an_error_and_not_an_empty_result(self, keycloak, answer):
        keycloak.get.return_value = answer
        with pytest.raises(KeycloakAdminError):
            list(KeycloakAdminClient().iter_lost_access_user_ids())

    def test_a_failed_sign_in_is_an_error(self, keycloak):
        keycloak.post.return_value = response(401)
        with pytest.raises(KeycloakAdminError):
            list(KeycloakAdminClient().iter_lost_access_user_ids())


class TestSweepLostAccess:
    def run(self, with_db, pages, has_access=None):
        with (
            patch('appointment.commands.sweep_lost_access._common_setup'),
            patch('appointment.commands.sweep_lost_access.get_engine_and_session', return_value=(None, with_db)),
            patch('appointment.commands.sweep_lost_access.KeycloakAdminClient') as client,
        ):
            client.return_value.iter_lost_access_user_ids.side_effect = pages
            client.return_value.has_access.return_value = False
            client.return_value.has_access.side_effect = has_access
            from appointment.commands.sweep_lost_access import run

            return run()

    def make_subscriber(self, make_pro_subscriber, make_external_connections, oidc_id):
        subscriber = make_pro_subscriber()
        make_external_connections(subscriber_id=subscriber.id, type=models.ExternalConnectionType.oidc, type_id=oidc_id)
        return subscriber

    def test_marks_only_the_subscribers_keycloak_names(
        self, with_db, monkeypatch, make_pro_subscriber, make_external_connections
    ):
        monkeypatch.setenv('AUTH_SCHEME', 'oidc')
        lapsed = self.make_subscriber(make_pro_subscriber, make_external_connections, 'lapsed')
        disabled = self.make_subscriber(make_pro_subscriber, make_external_connections, 'disabled')
        subscribed = self.make_subscriber(make_pro_subscriber, make_external_connections, 'subscribed')

        # A user can be in more than one search, and most Keycloak users never used Appointment
        pages = [['disabled', 'not-an-appointment-user'], ['lapsed', 'disabled']]
        assert self.run(with_db, lambda: iter(pages)) == 2

        with with_db() as db:
            assert repo.subscriber.get(db, lapsed.id).has_lost_access
            assert repo.subscriber.get(db, disabled.id).has_lost_access
            assert not repo.subscriber.get(db, subscribed.id).has_lost_access
            first_marked = repo.subscriber.get(db, lapsed.id).time_access_lost

        # Running again changes nothing
        assert self.run(with_db, lambda: iter(pages)) == 0
        with with_db() as db:
            assert repo.subscriber.get(db, lapsed.id).time_access_lost == first_marked

    def test_only_rechecks_previously_marked_owners_absent_from_searches(
        self, with_db, monkeypatch, make_pro_subscriber, make_external_connections
    ):
        monkeypatch.setenv('AUTH_SCHEME', 'oidc')
        owners = {
            name: self.make_subscriber(make_pro_subscriber, make_external_connections, name)
            for name in ('active', 'new', 'disabled', 'missing', 'renewed')
        }
        with with_db() as db:
            repo.subscriber.mark_access_lost_by_oidc_ids(db, ['disabled', 'missing', 'renewed'])

        lookup = Mock(side_effect=lambda oidc_id: oidc_id == 'renewed')
        assert self.run(with_db, lambda: iter([['new', 'disabled']]), lookup) == 1
        assert sorted(call.args[0] for call in lookup.call_args_list) == ['missing', 'renewed']
        with with_db() as db:
            offline = {name for name, owner in owners.items() if repo.subscriber.get(db, owner.id).has_lost_access}
            assert offline == {'new', 'disabled', 'missing'}

    def test_restore_does_not_clear_a_newer_loss(self, with_db, make_pro_subscriber, make_external_connections):
        owner = self.make_subscriber(make_pro_subscriber, make_external_connections, 'owner')
        with with_db() as db:
            repo.subscriber.mark_access_lost_by_oidc_ids(db, ['owner'])
            lost_at = repo.subscriber.lost_access_by_oidc_id(db)['owner']
            repo.subscriber.mark_access_restored(db, repo.subscriber.get(db, owner.id))
            repo.subscriber.mark_access_lost_by_oidc_ids(db, ['owner'])
            assert repo.subscriber.restore_access_if_unchanged(db, 'owner', lost_at) == 0
            assert repo.subscriber.get(db, owner.id).has_lost_access

    def test_a_failure_part_way_keeps_what_was_marked_and_is_raised(
        self, with_db, monkeypatch, make_pro_subscriber, make_external_connections
    ):
        monkeypatch.setenv('AUTH_SCHEME', 'oidc')
        lapsed = self.make_subscriber(make_pro_subscriber, make_external_connections, 'lapsed')

        def pages():
            yield ['lapsed']
            raise KeycloakAdminError('keycloak went away')

        with pytest.raises(KeycloakAdminError):
            self.run(with_db, pages)

        with with_db() as db:
            assert repo.subscriber.get(db, lapsed.id).has_lost_access

    def test_does_nothing_without_oidc(self, with_db, monkeypatch):
        monkeypatch.setenv('AUTH_SCHEME', 'password')
        pages = Mock()

        assert self.run(with_db, pages) == 0
        pages.assert_not_called()

    def test_command_queues_the_task(self):
        with patch('appointment.tasks.access.sweep_lost_access.delay') as delay:
            sweep_access()
        delay.assert_called_once()

    def test_is_scheduled_daily_by_default(self):
        from appointment.celery_app import celery

        entry = celery.conf.beat_schedule['sweep-lost-access']
        assert entry['task'] == 'appointment.tasks.access.sweep_lost_access'
        assert entry['schedule'] == 86400
