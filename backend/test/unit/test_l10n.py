import os

import pytest

from appointment.defines import SUPPORTED_LOCALES
from appointment.middleware.l10n import L10n, get_fluent, resolve_locale


@pytest.mark.parametrize(
    ('header', 'expected'),
    [
        ('en;q=0.2, DE-ch;q=0.9', ['de', 'en']),
        ('de-AT;q=0.6, en;q=0.6, de;q=0.5', ['de', 'en']),
        ('de;q=0, *;q=0.8', ['en']),
        ('de;q=broken, nl, en;q=0', ['en']),
        ('*;q=0.4, de;q=0.7', ['de', 'en']),
        ('*', ['en']),
        ('nl, *;q=0.5', ['en']),
        ('en;q=0, *;q=0.8, fr;q=0.4', ['de', 'fr']),
        ('en;q=0, *;q=0.8', ['de']),
        ('en;q=0, de;q=0, *;q=0.8', ['fr']),
        ('en;q=0.2, *;q=0.8', ['de', 'en']),
    ],
)
def test_accept_language_preference_order(header, expected, monkeypatch):
    monkeypatch.setattr('appointment.middleware.l10n.SUPPORTED_LOCALES', ['de', 'fr', 'it', 'ja', 'en'])
    assert L10n().parse_accept_language(header) == expected


def test_catalog_lookup_preserves_the_preference_list():
    locales = ['EN_us']
    translate = get_fluent(locales)

    assert locales == ['EN_us']
    assert translate('locale') == resolve_locale(locales[0]) == 'en'
    assert resolve_locale('unsupported', 'EN_us') == 'en'
    assert resolve_locale('de-@') == 'en'


def test_installed_catalogs_resolve_their_locale():
    if os.getenv('APPOINTMENT_REQUIRE_TRANSLATIONS') == 'true':
        assert set(SUPPORTED_LOCALES) == {'en', 'de', 'fr', 'it', 'ja'}
    for language in SUPPORTED_LOCALES:
        assert get_fluent([language])('locale') == language
