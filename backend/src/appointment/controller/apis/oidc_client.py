import datetime
import os

from authlib.integrations.requests_client import OAuth2Session
from requests import Response, RequestException, get

from appointment.utils import get_expiry_time_with_grace_period


def is_subscribed(token_data: dict | None) -> bool:
    """Return true if user is active and subscribed."""
    return bool(token_data) and token_data.get('is_subscribed') is True


class OIDCClient:
    client: OAuth2Session

    def __init__(self):
        self.client = OAuth2Session(
            client_id=os.getenv('OIDC_CLIENT_ID'), client_secret=os.getenv('OIDC_CLIENT_SECRET')
        )

    def introspect_token(self, access_token) -> dict | None:
        response: Response = self.client.introspect_token(
            os.getenv('OIDC_TOKEN_INTROSPECTION_URL'), token=access_token, token_type_hint='access_token'
        )

        data = response.json()

        expiry = data.get('exp')
        if expiry:
            # Grace period maxes out at 2 minutes (120 seconds)
            expiry = get_expiry_time_with_grace_period(expiry)
            if expiry < datetime.datetime.now(datetime.UTC).timestamp():
                return None

        # Ensure the token is ok
        if data.get('active') is not True:
            return None

        if 'locale' not in data:
            profile = self.get_profile(access_token, data.get('sub'))
            if profile is not None:
                data['locale'] = profile.get('locale')

        return data

    def get_profile(self, access_token: str, subject: str | None) -> dict | None:
        """Read the verified Keycloak profile when the introspection mapper omits locale."""
        introspection_url = os.getenv('OIDC_TOKEN_INTROSPECTION_URL', '')
        suffix = '/protocol/openid-connect/token/introspect'
        if not subject or not introspection_url.endswith(suffix):
            return None

        url = introspection_url.removesuffix(suffix) + '/protocol/openid-connect/userinfo'
        try:
            response = get(url, headers={'Authorization': f'Bearer {access_token}'}, timeout=3, allow_redirects=False)
            if response.status_code != 200:
                return None
            profile = response.json()
        except (RequestException, ValueError):
            return None

        if isinstance(profile, dict) and profile.get('sub') == subject:
            return profile
        return None
