import re
from functools import lru_cache
from os import path
from starlette_context.plugins import Plugin
from fastapi import Request
from fluent.runtime import FluentLocalization, FluentResourceLoader

from ..defines import SUPPORTED_LOCALES, FALLBACK_LOCALE, BASE_PATH


# An Accept-Language item with its optional HTTP quality weight.
LANGUAGE_RANGE = re.compile(
    r'([a-z]{1,8}(?:-[a-z0-9]{1,8})*|\*)[ \t]*(?:;[ \t]*q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?|\.\d{1,3}))?',
    re.IGNORECASE,
)


def match_locale(preferred: str | None) -> str | None:
    """Map a preference to a shipped catalog, including its regional variants."""
    if not isinstance(preferred, str):
        return None
    tag = preferred.strip().replace('_', '-').lower()
    if not re.fullmatch(r'[a-z]{1,8}(?:-[a-z0-9]{1,8})*', tag):
        return None
    while tag:
        for supported in SUPPORTED_LOCALES:
            if tag == supported.lower():
                return supported
        tag = tag.rpartition('-')[0]
    return None


def resolve_locale(preferred: str | None, fallback: str = FALLBACK_LOCALE) -> str:
    return match_locale(preferred) or match_locale(fallback) or FALLBACK_LOCALE


@lru_cache(maxsize=16)
def _load_catalog_resources(roots: tuple[str, ...], locale: str, resource_ids: tuple[str, ...]):
    loader = FluentResourceLoader(list(roots))
    return tuple(loader.resources(locale, list(resource_ids)))


class _CatalogResourceLoader(FluentResourceLoader):
    def resources(self, locale: str, resource_ids: list[str]):
        yield from _load_catalog_resources(tuple(self.roots), locale, tuple(resource_ids))


# Share the parsed catalogs. Each formatter keeps its own lazily initialized bundles.
_catalog_loader = _CatalogResourceLoader(path.join(BASE_PATH, 'l10n', '{locale}'))


def get_fluent(locales: list[str]):
    """Provide Fluent's format_value function for the supported preferences."""
    supported = dict.fromkeys(locale for tag in locales if (locale := match_locale(tag)))
    supported[FALLBACK_LOCALE] = None
    return FluentLocalization(list(supported), ['main.ftl', 'email.ftl'], _catalog_loader).format_value


class L10n(Plugin):
    """Provides fluent's format_value function via context['l10n']"""

    key = 'l10n'

    def parse_accept_language(self, accept_language_header: str) -> list[str]:
        preferences = {}
        for index, item in enumerate(accept_language_header.split(',')):
            match = LANGUAGE_RANGE.fullmatch(item.strip())
            if not match:
                continue
            tag, weight = match.groups()
            locale = '*' if tag == '*' else match_locale(tag)
            if locale is not None:
                rank = (float(weight or 1), -index)
                preferences[locale] = max(rank, preferences.get(locale, (0, 0)))

        # A wildcard applies only to languages without an explicit weight. Pick
        # one representative, preferring English, to keep Fluent's fallback short.
        wildcard = preferences.pop('*', (0, 0))
        if wildcard[0] > 0:
            for locale in (FALLBACK_LOCALE, *SUPPORTED_LOCALES):
                if locale not in preferences:
                    preferences[locale] = wildcard
                    break
        ranked = sorted(preferences, key=preferences.__getitem__, reverse=True)
        return [locale for locale in ranked if preferences[locale][0] > 0] or [FALLBACK_LOCALE]

    def get_fluent_with_header(self, accept_languages):
        supported_locales = self.parse_accept_language(accept_languages)

        return get_fluent(supported_locales)

    async def process_request(self, request: Request):
        return self.get_fluent_with_header(request.headers.get('accept-language', FALLBACK_LOCALE))
