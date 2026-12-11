import { expect, test, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia } from 'pinia';
import { setupServer } from 'msw/node';
import { HttpResponse, http } from 'msw';
import App from '@/App.vue';
import router from '@/router';
import i18ninstance, { i18n } from '@/composables/i18n';
import useDayJS from '@/composables/dayjs';
import { apiUrlKey } from '@/keys';
import { useUserStore } from '@/stores/user-store';
import withSetup from '../utils/with-setup';

const { addUserLoaded } = vi.hoisted(() => ({ addUserLoaded: vi.fn(() => () => {}) }));
vi.mock('@/composables/oidcUserManager', () => ({ userManager: { events: { addUserLoaded } } }));
vi.mock('@/composables/authSchemes', () => ({ isOidcAuth: true, isPasswordAuth: false, isAccountsAuth: false }));

const API_URL = 'http://localhost';

test.skipIf(!i18n.availableLocales.includes('de'))(
  'uses the renewed profile, ignores a stale response and keeps public booking in the browser language',
  async () => {
    vi.spyOn(window.navigator, 'languages', 'get').mockReturnValue(['en-US']);
    const staleProfile = Promise.withResolvers();
    const staleRequestStarted = Promise.withResolvers();
    const apiHeaders = [];
    const server = setupServer(
      http.get(`${API_URL}/session-info`, () => HttpResponse.json(true)),
      http.get(`${API_URL}/me`, async ({ request }) => {
        apiHeaders.push(request.headers.get('accept-language'));
        const token = request.headers.get('authorization');
        if (token === 'Bearer stale') {
          staleRequestStarted.resolve();
          await staleProfile.promise;
          return HttpResponse.json({ detail: { id: 'INVALID_TOKEN' } }, { status: 401 });
        }
        return HttpResponse.json({
          id: 1,
          email: 'owner@example.com',
          is_setup: true,
          language: token === 'Bearer initial' ? 'de' : 'en',
          preferred_locale: token === 'Bearer initial' ? 'de' : null,
        });
      }),
      http.get(`${API_URL}/me/signature`, () => HttpResponse.json({ url: 'https://example.org' })),
      http.all(`${API_URL}/*`, () => HttpResponse.json({})),
    );
    server.listen();
    const pinia = createPinia();
    const app = withSetup().use(pinia);
    const user = useUserStore();
    user.data.accessToken = 'initial';
    await router.push('/availability');
    const wrapper = mount(App, {
      global: {
        plugins: [pinia, router, i18ninstance, { install: (app) => useDayJS(app, i18n.locale) }],
        provide: { [apiUrlKey]: API_URL },
        stubs: { RouterView: true },
      },
    });
    try {
      await vi.waitFor(() => expect(i18n.locale.value).toBe('de'));
      expect(user.data.settings.localeSource).toBe('keycloak');
      await router.push('/booking/cancel/1/token');
      await vi.waitFor(() => expect(i18n.locale.value).toBe('en'));
      await router.push('/docs/using-zoom');
      await vi.waitFor(() => expect(i18n.locale.value).toBe('de'));
      await router.push('/availability');

      const [onUserLoaded] = addUserLoaded.mock.calls[0];
      const stale = onUserLoaded({ access_token: 'stale' });
      await staleRequestStarted.promise;
      await onUserLoaded({ access_token: 'renewed' });
      staleProfile.resolve();
      await stale;

      expect(user.data.accessToken).toBe('renewed');
      expect(user.data.settings.language).toBeNull();
      expect(router.currentRoute.value.path).toBe('/availability');
      await vi.waitFor(() => expect(i18n.locale.value).toBe('en'));
      expect(apiHeaders).toEqual(['en', 'en', 'en']);
    } finally {
      staleProfile.resolve();
      wrapper.unmount();
      app.unmount();
      server.close();
      window.localStorage.clear();
      vi.restoreAllMocks();
    }
  }
);

test.skipIf(!i18n.availableLocales.includes('de')).each([
  [1, 'info.bookingSuccessfullyConfirmed'],
  [0, 'info.bookingSuccessfullyDenied'],
])('shows the signed-in owner the localized decision result for %i', async (decision, titleKey) => {
  vi.spyOn(window.navigator, 'languages', 'get').mockReturnValue(['en-US']);
  const sessionLanguage = Promise.withResolvers();
  const sessionResponse = Promise.withResolvers();
  const decisions = [];
  const server = setupServer(
    http.get(`${API_URL}/session-info`, async ({ request }) => {
      sessionLanguage.resolve(request.headers.get('accept-language'));
      await sessionResponse.promise;
      return HttpResponse.json(true);
    }),
    http.get(`${API_URL}/me`, () => HttpResponse.json({
      id: 1, email: 'owner@example.com', is_setup: true, language: 'de', preferred_locale: 'de',
    })),
    http.put(`${API_URL}/schedule/public/availability/booking`, async ({ request }) => {
      decisions.push(await request.json());
      return HttpResponse.json({ attendee: { email: 'visitor@example.com' } });
    }),
    http.all(`${API_URL}/*`, () => HttpResponse.json({})),
  );
  server.listen();
  const pinia = createPinia();
  const app = withSetup().use(pinia);
  const user = useUserStore();
  user.data.accessToken = 'owner';
  user.data.settings.language = 'de';
  user.data.settings.localeSource = 'keycloak';
  await router.push(`/user/owner/signature/confirm/1/token/${decision}`);
  const wrapper = mount(App, {
    global: {
      plugins: [pinia, router, i18ninstance, { install: (app) => useDayJS(app, i18n.locale) }],
      provide: { [apiUrlKey]: API_URL },
    },
  });
  try {
    expect(await sessionLanguage.promise).toBe('de');
    expect(wrapper.find('main h1').exists()).toBe(false);
    expect(decisions).toEqual([]);
    sessionResponse.resolve();
    await vi.waitFor(() => {
      expect(wrapper.get('main h1').text()).toBe(i18n.t(titleKey, {}, { locale: 'de' }));
    });
    expect(i18n.locale.value).toBe('de');
    expect(decisions).toEqual([expect.objectContaining({ confirmed: decision === 1 })]);
  } finally {
    sessionResponse.resolve();
    wrapper.unmount();
    app.unmount();
    server.close();
    window.localStorage.clear();
    vi.restoreAllMocks();
  }
});
