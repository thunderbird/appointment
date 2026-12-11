import { afterEach, expect, test } from 'vitest';
import { flushPromises, mount } from '@vue/test-utils';
import { createTestingPinia } from '@pinia/testing';
import { createMemoryHistory, createRouter } from 'vue-router';
import useDayJS from '@/composables/dayjs';
import i18n from '@/composables/i18n';
import SettingsView from '@/views/SettingsView/index.vue';

const initialLocale = i18n.global.locale.value;
let wrapper;

afterEach(() => {
  wrapper?.unmount();
  i18n.global.locale.value = initialLocale;
  window.localStorage.clear();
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
