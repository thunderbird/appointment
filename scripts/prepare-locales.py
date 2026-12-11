"""Prepare Appointment catalogs from a local checkout of thunderbird/thundermail-l10n."""

import argparse
import json
from pathlib import Path

from fluent.syntax import FluentParser, ast


LOCALES = ('de', 'fr', 'it', 'ja')
PROJECT = Path(__file__).resolve().parents[1]


def unique_messages(pairs):
    messages = {}
    for key, value in pairs:
        if key in messages:
            raise ValueError(f'Duplicate Vue message key: {key}')
        messages[key] = value
    return messages


def validate_messages(messages, source):
    if not isinstance(messages, dict) or not messages:
        raise ValueError(f'Expected a non-empty JSON object in {source}')
    for key, value in messages.items():
        if isinstance(value, dict):
            validate_messages(value, source)
        elif not isinstance(value, str):
            raise ValueError(f'Expected a message string for {key} in {source}')


def prepare(source, output):
    messages = {}
    resources = {}
    parser = FluentParser()
    for locale in LOCALES:
        catalog = source / locale / 'appointment'
        vue = catalog / 'messages.json'
        try:
            messages[locale] = json.loads(vue.read_text(encoding='utf-8'), object_pairs_hook=unique_messages)
        except ValueError as error:
            raise ValueError(f'Invalid Vue catalog in {vue}: {error}') from error
        validate_messages(messages[locale], vue)
        keys = set()
        for name in ('main.ftl', 'email.ftl'):
            resource = catalog / name
            contents = resource.read_text(encoding='utf-8')
            entries = parser.parse(contents).body
            resource_keys = []
            for entry in entries:
                if isinstance(entry, ast.Junk):
                    raise ValueError(f'Invalid Fluent message in {resource}: {entry.content}')
                if isinstance(entry, (ast.Message, ast.Term)):
                    key = ('-' if isinstance(entry, ast.Term) else '') + entry.id.name
                    if key in keys:
                        raise ValueError(f'Duplicate Fluent key in {resource}: {key}')
                    keys.add(key)
                    resource_keys.append(key)
            if not resource_keys:
                raise ValueError(f'No Fluent messages in {resource}')
            if name == 'main.ftl':
                locale_message = next(
                    (entry.value for entry in entries if isinstance(entry, ast.Message) and entry.id.name == 'locale'),
                    None,
                )
                elements = locale_message.elements if locale_message else []
                if len(elements) != 1 or not isinstance(elements[0], ast.TextElement) or elements[0].value != locale:
                    raise ValueError(f'Expected locale = {locale} in {resource}')
            resources[locale, name] = contents

    vue = output / 'frontend/src/locales/generated.json'
    vue.parent.mkdir(parents=True, exist_ok=True)
    vue.write_text(json.dumps(messages, ensure_ascii=False) + '\n', encoding='utf-8')
    for (locale, name), contents in resources.items():
        path = output / 'backend/src/appointment/l10n' / locale / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding='utf-8')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('checkout', type=Path)
    cli.add_argument('--output', type=Path, default=PROJECT)
    args = cli.parse_args()
    prepare(args.checkout, args.output)
