"""Reads users from the Keycloak Admin REST API, as the backend's own service account."""

import os
from collections.abc import Iterator
from urllib.parse import quote

import requests

INTROSPECTION_SUFFIX = '/protocol/openid-connect/token/introspect'
PAGE_SIZE = 500
TIMEOUT_SECONDS = 30

# Each of these selects users who may not use the service.
# `no` is the value Accounts used to write for `false`.
LOST_ACCESS_QUERIES = (
    {'enabled': 'false'},
    {'q': 'is_subscribed:false'},
    {'q': 'is_subscribed:no'},
)


class KeycloakAdminError(Exception):
    """Raise when the Admin API can't be reached, or doesn't answer the way we expect."""


def has_lost_access(user: dict) -> bool:
    """Whether Keycloak says the user may not use the service.

    A user without the `is_subscribed` attribute, or with a value we don't know, is left alone."""
    if user.get('enabled') is False:
        return True

    values = (user.get('attributes') or {}).get('is_subscribed') or []
    return any(value in ('false', 'no') for value in values)


class KeycloakAdminClient:
    def __init__(self):
        self.client_id = os.getenv('OIDC_CLIENT_ID')
        self.client_secret = os.getenv('OIDC_CLIENT_SECRET')
        self.token = None

        # e.g. https://auth.example.org/realms/tbpro
        introspection_url = os.getenv('OIDC_TOKEN_INTROSPECTION_URL', '')
        if not introspection_url.endswith(INTROSPECTION_SUFFIX):
            raise KeycloakAdminError('OIDC_TOKEN_INTROSPECTION_URL is not a Keycloak introspection url')
        realm_url = introspection_url.removesuffix(INTROSPECTION_SUFFIX)
        self.token_url = f'{realm_url}/protocol/openid-connect/token'

        base_url, separator, realm = realm_url.rpartition('/realms/')
        if not separator or not realm:
            raise KeycloakAdminError('OIDC_TOKEN_INTROSPECTION_URL does not name a realm')
        self.users_url = f'{base_url}/admin/realms/{realm}/users'

    def _refresh_token(self):
        """Sign in as the client's service account."""
        try:
            response = requests.post(
                self.token_url,
                data={'grant_type': 'client_credentials'},
                auth=(self.client_id, self.client_secret),
                timeout=TIMEOUT_SECONDS,
                allow_redirects=False,
            )
            response.raise_for_status()
            self.token = response.json()['access_token']
        except (requests.RequestException, ValueError, KeyError, TypeError) as ex:
            raise KeycloakAdminError(f'Could not sign in as the service account: {ex}') from ex

    def _get(self, url: str, params: dict | None = None, *, allow_missing: bool = False):
        """Renew the short-lived service token once when refused."""
        if not self.token:
            self._refresh_token()

        try:
            for attempt in range(2):
                response = requests.get(
                    url,
                    params=params,
                    headers={'Authorization': f'Bearer {self.token}'},
                    timeout=TIMEOUT_SECONDS,
                    allow_redirects=False,
                )
                if response.status_code == 401 and attempt == 0:
                    self._refresh_token()
                    continue
                break

            if allow_missing and response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as ex:
            raise KeycloakAdminError(f'Could not read Keycloak users: {ex}') from ex

    def has_access(self, oidc_id: str) -> bool:
        """Only restore a matching, enabled user with an explicit subscription."""
        user = self._get(f'{self.users_url}/{quote(oidc_id, safe="")}', allow_missing=True)
        if user is None:
            return False
        if not isinstance(user, dict) or user.get('id') != oidc_id:
            raise KeycloakAdminError('Unexpected user returned by Keycloak')
        attributes = user.get('attributes') or {}
        return user.get('enabled') is True and attributes.get('is_subscribed') == ['true']

    def _get_users(self, params: dict) -> list[dict]:
        users = self._get(self.users_url, params)

        if not isinstance(users, list):
            raise KeycloakAdminError('Unexpected answer while listing users')
        return users

    def iter_lost_access_user_ids(self) -> Iterator[list[str]]:
        """Yields, one page at a time, the ids of the users who may not use the service.

        Keycloak keeps no record of when a user changed, so this is everyone who is without access today
        and not only those who lost it recently. An id can be yielded more than once.

        Every user is checked again here: a server that ignores a search parameter answers with all of its users,
        and that must never be read as "everyone lost access"."""
        for query in LOST_ACCESS_QUERIES:
            first = 0
            while True:
                users = self._get_users({**query, 'first': first, 'max': PAGE_SIZE})
                ids = [
                    user['id'] for user in users if isinstance(user, dict) and user.get('id') and has_lost_access(user)
                ]
                if ids:
                    yield ids
                if len(users) < PAGE_SIZE:
                    break
                first += PAGE_SIZE
