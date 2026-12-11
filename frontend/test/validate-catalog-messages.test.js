// @vitest-environment node

import { spawnSync } from 'node:child_process';
import { resolve } from 'node:path';
import process from 'node:process';
import { expect, test } from 'vitest';

const validator = resolve(import.meta.dirname, '../scripts/validate-catalog-messages.mjs');

test('reports the locale and key of a malformed Vue I18n message', () => {
  const result = spawnSync(process.execPath, [validator], {
    input: JSON.stringify({ fr: { booking: { title: 'Bienvenue {name' } } }),
    encoding: 'utf8',
  });

  expect(result.status).toBe(1);
  expect(result.stderr).toContain('Invalid Vue I18n message at fr.booking.title');
});
