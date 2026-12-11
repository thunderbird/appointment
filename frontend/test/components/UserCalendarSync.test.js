import { expect, test } from 'vitest';
import { mount } from '@vue/test-utils';
import { createTestingPinia } from '@pinia/testing';
import { createI18n } from 'vue-i18n';
import { nextTick } from 'vue';
import dayjs from 'dayjs';
import { dayjsKey, refreshKey } from '@/keys';
import UserCalendarSync from '@/views/DashboardView/components/UserCalendarSync.vue';

test('renders the last sync time in the active locale with no saved language', async ({ onTestFinished }) => {
  const pinia = createTestingPinia({
    stubActions: false,
    initialState: {
      user: { data: { settings: { language: null } } },
      calendars: { calendars: [{ id: 1, connected: true }] },
      schedules: { schedules: [{ calendar_id: 1 }] },
    },
  });
  const i18n = createI18n({
    legacy: false,
    locale: 'de',
    messages: { de: { label: { updated: 'Aktualisiert' } }, fr: { label: { updated: 'Mis à jour' } } },
  });
  const wrapper = mount(UserCalendarSync, {
    props: { activeDate: dayjs(), loading: false },
    global: {
      plugins: [pinia, i18n],
      provide: { [dayjsKey]: dayjs, [refreshKey]: () => {} },
    },
  });
  onTestFinished(() => wrapper.unmount());

  expect(wrapper.get('.user-updated-at').text()).toBe('Aktualisiert jetzt');

  i18n.global.locale.value = 'fr';
  await nextTick();
  expect(wrapper.get('.user-updated-at').text()).toBe('Mis à jour maintenant');
});
