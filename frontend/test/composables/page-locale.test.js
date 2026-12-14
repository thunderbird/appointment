import process from 'node:process';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { i18n, profileLocale, resolveLocale } from '@/composables/i18n';
import { initializePageLocale, pageLocale, USER_STORAGE_KEY } from '@/composables/page-locale';

vi.mock('@/composables/authSchemes', () => ({ isOidcAuth: true }));

beforeEach(() => {
  vi.spyOn(window.navigator, 'languages', 'get').mockReturnValue(['es-MX', 'en-GB', 'de']);
});

afterEach(() => {
  window.localStorage.clear();
  window.history.replaceState(null, '', '/');
  document.documentElement.lang = 'en';
  i18n.locale.value = 'en';
  vi.restoreAllMocks();
});

test.runIf(process.env.APPOINTMENT_REQUIRE_TRANSLATIONS === 'true')('loads the prepared catalogs in CI', () => {
  expect(i18n.availableLocales).toEqual(['de', 'en', 'fr', 'it', 'ja']);
});

test.skipIf(!i18n.availableLocales.includes('de'))('normalizes a regional account preference', () => {
  expect(resolveLocale(' DE_ch ')).toBe('de');
});

test('normalizes supported preferences and uses the first available browser locale', () => {
  expect(resolveLocale('sv-SE')).toBe('en');
  expect(resolveLocale('de-@')).toBe('en');
});

test.skipIf(!i18n.availableLocales.includes('de')).each([
  '/user/owner', '/user/owner/slug', '/booking/cancel/1/token', '/login',
])(
  'uses the browser locale at %s even with a stored account preference',
  (path) => {
    window.history.replaceState(null, '', path);
    window.localStorage.setItem(USER_STORAGE_KEY, JSON.stringify({ accessToken: 'stored', settings: { language: 'de', localeSource: 'keycloak' } }));
    initializePageLocale();

    expect(document.documentElement.lang).toBe('en');
    expect(pageLocale(path, 'de')).toBe('en');
  }
);

test.skipIf(!i18n.availableLocales.includes('de')).each([
  '/user/owner/sig/confirm/1/token/1', '/user/owner/sig/confirm/1/token/0/', '/docs/using-zoom',
])(
  'uses the signed-in locale at %s',
  (path) => {
    window.history.replaceState(null, '', path);
    window.localStorage.setItem(USER_STORAGE_KEY, JSON.stringify({ accessToken: 'stored', settings: { language: 'de', localeSource: 'keycloak' } }));
    initializePageLocale();

    expect(document.documentElement.lang).toBe('de');
    expect(pageLocale(path, 'de')).toBe('de');
  }
);

test('uses the browser locale for Zoom help without a signed-in account', () => {
  const path = '/docs/using-zoom';
  window.history.replaceState(null, '', path);
  initializePageLocale();

  expect(document.documentElement.lang).toBe('en');
  expect(pageLocale(path)).toBe('en');
});

test('falls back when the cached profile cannot authenticate or has no saved preference', () => {
  window.history.replaceState(null, '', '/settings');

  for (const saved of [
    { settings: { language: 'de', localeSource: 'keycloak' } },
    { accessToken: 'stored', settings: { language: 'de' } },
    { accessToken: 'stored', settings: { language: null, localeSource: 'keycloak' } },
    { accessToken: 'stored', settings: { language: 'xx-YY', localeSource: 'keycloak' } },
  ]) {
    window.localStorage.setItem(USER_STORAGE_KEY, JSON.stringify(saved));
    document.documentElement.lang = 'de';
    i18n.locale.value = 'de';
    initializePageLocale();
    expect(i18n.locale.value).toBe('en');
    expect(document.documentElement.lang).toBe('en');
  }
});

test('accepts only the verified profile locale from persisted settings', () => {
  expect(profileLocale({ language: 'de' })).toBeNull();
  expect(profileLocale({ language: 'de', localeSource: 'keycloak' })).toBe('de');
  expect(profileLocale({ language: null, localeSource: 'keycloak' })).toBeNull();
});

test.skipIf(!i18n.availableLocales.includes('de'))('sets the Keycloak locale before services-ui loads', async () => {
  window.history.replaceState(null, '', '/settings');
  const settings = { language: ' DE_at ', localeSource: 'keycloak' };
  window.localStorage.setItem(USER_STORAGE_KEY, JSON.stringify({ accessToken: 'stored', settings }));
  initializePageLocale();

  vi.resetModules();
  const { NoticeBar, NoticeBarTypes, StandardFooter } = await import('@thunderbirdops/services-ui');
  const footer = mount(StandardFooter, { props: { contributeToThisSiteUrl: 'https://example.org' } });
  const notice = mount(NoticeBar, { props: { type: NoticeBarTypes.Warning, closable: true } });
  try {
    expect(document.documentElement.lang).toBe('de');
    expect(i18n.locale.value).toBe('de');
    expect(footer.text()).toContain('Zu dieser Website beitragen');
    expect(notice.get('button').attributes('aria-label')).toBe('Schließen');
  } finally {
    notice.unmount();
    footer.unmount();
  }
});
