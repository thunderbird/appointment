import { afterAll, afterEach, beforeAll, expect, test, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { createPinia } from 'pinia';
import { setupServer } from 'msw/node';
import { HttpResponse, http } from 'msw';
import App from '@/App.vue';
import router from '@/router';
import i18ninstance from '@/composables/i18n';
import useDayJS from '@/composables/dayjs';
import { apiUrlKey } from '@/keys';
import { useUserStore } from '@/stores/user-store';
import { useCalendarStore } from '@/stores/calendar-store';
import { useAppointmentStore } from '@/stores/appointment-store';
import { BookingsFilterOptions, BookingsSortOptions } from '@/definitions';
import withSetup from '../utils/with-setup';

const API_URL = 'http://localhost';

// The backend rejects the expired token and accepts the one issued at sign-in.
const server = setupServer(
  http.get(`${API_URL}/session-info`, () => HttpResponse.json(true)),
  http.post(`${API_URL}/token`, () => HttpResponse.json({ access_token: 'fresh', token_type: 'bearer' })),
  http.get(`${API_URL}/me`, () => HttpResponse.json({ email: 'owner@example.com', is_setup: true })),
  http.all(`${API_URL}/*`, ({ request }) => (request.headers.get('authorization') === 'Bearer expired'
    ? HttpResponse.json({ detail: { id: 'INVALID_TOKEN' } }, { status: 401 })
    : HttpResponse.json({}))),
);

beforeAll(() => server.listen());
afterAll(() => server.close());

let app;
let wrapper;
afterEach(() => {
  wrapper.unmount();
  app.unmount();
  window.localStorage.clear();
  window.sessionStorage.clear();
  server.resetHandlers();
});

test.each([1, 2])('signing in again after %i expired requests returns to the intended page', async (requestCount) => {
  const delayedResponse = Promise.withResolvers();
  server.use(http.get(`${API_URL}/me/calendars`, async ({ request }) => {
    if (request.headers.get('authorization') === 'Bearer expired') {
      await delayedResponse.promise;
      return HttpResponse.json({ detail: { id: 'INVALID_TOKEN' } }, { status: 401 });
    }
    return HttpResponse.json([]);
  }));

  const pinia = createPinia();
  app = withSetup().use(pinia);
  useUserStore().data.accessToken = 'expired';
  const confirmLink = '/user/owner/signature/confirm/1/token/1';
  await router.push(confirmLink);

  wrapper = mount(App, {
    global: {
      plugins: [pinia, router, i18ninstance, { install: (app) => useDayJS(app, 'en') }],
      provide: { [apiUrlKey]: API_URL },
    },
  });
  // A calendar request from the previous page finishes after the login redirect.
  const pendingRequest = requestCount === 2 ? useCalendarStore().fetch() : null;
  await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'));
  delayedResponse.resolve();
  await pendingRequest;

  // The identity provider sends the user back here after sign-in.
  await router.push('/post-login/one-time-token');

  await vi.waitFor(() => expect(router.currentRoute.value.fullPath).toBe(confirmLink));
});

test('resets appointment store filter and sort on 401 INVALID_TOKEN', async () => {
  const pinia = createPinia();
  app = withSetup().use(pinia);
  useUserStore().data.accessToken = 'expired';
  const appointmentStore = useAppointmentStore();
  appointmentStore.selectedFilter = BookingsFilterOptions.Unconfirmed;
  appointmentStore.selectedSort = BookingsSortOptions.MeetingDate;

  await router.push('/bookings');

  wrapper = mount(App, {
    global: {
      plugins: [pinia, router, i18ninstance, { install: (app) => useDayJS(app, 'en') }],
      provide: { [apiUrlKey]: API_URL },
    },
  });

  await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('login'));
  expect(appointmentStore.selectedFilter).toBe(BookingsFilterOptions.All);
  expect(appointmentStore.selectedSort).toBe(BookingsSortOptions.DateRequested);
});

test('a signed-in user without a subscription is sent to the Accounts subscribe page', async () => {
  window.__APP_CONFIG__ = { tbAccountDashboardUrl: 'https://accounts.example.test/dashboard' };
  const assign = vi.fn();
  vi.stubGlobal('location', { ...window.location, assign });

  // The backend refuses every authenticated request from this user.
  server.use(http.all(`${API_URL}/*`, () => HttpResponse.json(
    { detail: { id: 'SUBSCRIPTION_REQUIRED' } },
    { status: 403 },
  )));

  const pinia = createPinia();
  app = withSetup().use(pinia);
  const user = useUserStore();
  user.data.accessToken = 'unsubscribed';
  await router.push('/');

  wrapper = mount(App, {
    global: {
      plugins: [pinia, router, i18ninstance, { install: (app) => useDayJS(app, 'en') }],
      provide: { [apiUrlKey]: API_URL },
    },
  });
  await useCalendarStore().fetch();

  await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('https://accounts.example.test/subscribe'));
  expect(user.authenticated).toBe(false);

  vi.unstubAllGlobals();
  delete window.__APP_CONFIG__;
});
