"""Reconcile public booking access with Keycloak even when owners never sign in."""

import logging

from ..controller.apis.keycloak_admin_client import KeycloakAdminClient
from ..database import repo
from ..defines import AuthScheme
from ..dependencies.database import get_engine_and_session
from ..main import _common_setup


def run():
    _common_setup()

    # Only Keycloak knows about access
    if not AuthScheme.is_oidc():
        logging.info('[sweep_lost_access] Skipped, the auth scheme is not oidc')
        return 0

    _, SessionLocal = get_engine_and_session()
    client = KeycloakAdminClient()
    with SessionLocal() as db:
        candidates = repo.subscriber.lost_access_by_oidc_id(db)
    seen = 0
    marked = 0
    restored = 0

    try:
        # Work a page at a time. Anything marked before a failure is still correct, the next run does the rest.
        for oidc_ids in client.iter_lost_access_user_ids():
            seen += len(oidc_ids)
            for oidc_id in oidc_ids:
                candidates.pop(oidc_id, None)
            with SessionLocal() as db:
                marked += repo.subscriber.mark_access_lost_by_oidc_ids(db, oidc_ids)

        for oidc_id, lost_at in candidates.items():
            if client.has_access(oidc_id):
                with SessionLocal() as db:
                    restored += repo.subscriber.restore_access_if_unchanged(db, oidc_id, lost_at)
    finally:
        logging.info(f'[sweep_lost_access] {marked} newly marked, {restored} restored, {seen} without access seen')

    return marked
