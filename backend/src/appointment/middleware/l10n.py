from functools import lru_cache
from os import path
from starlette_context.plugins import Plugin
from fastapi import Request
from fluent.runtime import FluentLocalization, FluentResourceLoader

from ..defines import SUPPORTED_LOCALES, FALLBACK_LOCALE, BASE_PATH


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
    """Provides fluent's format_value function for given locales"""

    # Make sure our fallback locale is always in locales
    if FALLBACK_LOCALE not in locales:
        locales = [*locales, FALLBACK_LOCALE]

    fluent = FluentLocalization(locales, ['main.ftl', 'email.ftl'], _catalog_loader)

    return fluent.format_value


class L10n(Plugin):
    """Provides fluent's format_value function via context['l10n']"""

    key = 'l10n'

    def parse_accept_language(self, accept_language_header):
        languages = accept_language_header.split(',')
        parsed_locales = []

        for language in languages:
            split_language = language.split(';')
            if len(split_language) == 1:
                language = language.strip()
            else:
                language, _ = split_language
                language = language.strip()

            if language in SUPPORTED_LOCALES or language == '*':
                parsed_locales.append(language)

        if len(parsed_locales) == 0 or parsed_locales[0] == '*':
            parsed_locales = [FALLBACK_LOCALE]

        return parsed_locales

    def get_fluent_with_header(self, accept_languages):
        supported_locales = self.parse_accept_language(accept_languages)

        return get_fluent(supported_locales)

    async def process_request(self, request: Request):
        return self.get_fluent_with_header(request.headers.get('accept-language', FALLBACK_LOCALE))
