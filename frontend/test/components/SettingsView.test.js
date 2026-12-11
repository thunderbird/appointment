import { afterEach, expect, test, vi } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { createTestingPinia } from '@pinia/testing';
import { createMemoryHistory, createRouter } from 'vue-router';
import useDayJS from '@/composables/dayjs';
import i18n from '@/composables/i18n';
import { callKey } from '@/keys';
import { useSettingsStore } from '@/stores/settings-store';
import { useUserStore } from '@/stores/user-store';
import SettingsView from '@/views/SettingsView/index.vue';

const initialLocale = i18n.global.locale.value;
let wrapper;

afterEach(() => {
  wrapper?.unmount();
  i18n.global.locale.value = initialLocale;
  window.localStorage.clear();
  vi.restoreAllMocks();
});

test('shows a profile refresh error after a successful save', async () => {
  i18n.global.locale.value = 'en';
  vi.spyOn(window, 'scrollTo').mockImplementation(() => {});
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/settings/:view?', name: 'settings', component: SettingsView }],
  });
  await router.push('/settings');
  window.localStorage.setItem('tba/user', JSON.stringify({ isSetup: true, settings: {} }));
  const pinia = createTestingPinia();
  const put = vi.fn(() => ({ json: async () => ({ error: { value: null } }) }));

  wrapper = mount(SettingsView, {
    global: {
      plugins: [router, i18n, pinia, { install: (app) => useDayJS(app, 'en') }],
      provide: { [callKey]: () => ({ put }) },
      stubs: { AccountSettings: true, Preferences: true, ConnectedApplications: true },
    },
  });
  const settings = useSettingsStore(pinia);
  const user = useUserStore(pinia);
  settings.currentState = { displayName: 'New name', changedCalendars: {}, changedCalendarColors: {} };
  user.profile.mockResolvedValue({ error: { detail: { message: 'Could not refresh profile' } } });
  await flushPromises();

  const saveButton = wrapper.findAll('button').find((button) => button.text() === i18n.global.t('label.saveChanges'));
  await saveButton.trigger('click');
  await flushPromises();

  expect(put).toHaveBeenCalledOnce();
  expect(user.profile).toHaveBeenCalledOnce();
  expect(settings.isDirty).toBe(false);
  expect(wrapper.text()).toContain('Could not refresh profile');
  expect(wrapper.text()).toContain(i18n.global.t('info.settingsSavedSuccessfully'));
  expect(wrapper.text()).not.toContain('[object Object]');
});

test.each([
  ['en', false],
  ['en', true],
  ['de', false],
  ['de', true],
])('opens each available settings section in %s when isSetup is %s', async (locale, isSetup) => {
  i18n.global.locale.value = locale;
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/settings/:view?', name: 'settings', component: SettingsView }],
  });
  window.localStorage.setItem('tba/user', JSON.stringify({ isSetup, settings: {} }));
  await router.push('/settings');

  wrapper = mount(SettingsView, {
    global: {
      plugins: [router, i18n, createTestingPinia(), { install: (app) => useDayJS(app, locale) }],
      stubs: { AccountSettings: true, Preferences: true, ConnectedApplications: true },
    },
  });
  await flushPromises();

  const sectionIds = isSetup ? ['accountSettings', 'preferences', 'connectedApplications'] : ['accountSettings'];
  expect(wrapper.findAll('aside button')).toHaveLength(sectionIds.length);

  for (const id of sectionIds) {
    const button = wrapper.get(`[data-testid="settings-${id}-settings-btn"]`);
    const label = `heading.${id}`;
    expect(i18n.global.te(label)).toBe(true);
    expect(button.text()).toBe(i18n.global.t(label));
    await button.trigger('click');
    await flushPromises();
    expect(router.currentRoute.value.hash).toBe(`#${id}`);
    expect(wrapper.find(`#${id}`).exists()).toBe(true);
  }
});
