<script setup lang="ts">
import { inject, onMounted, ref, watch } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { useI18n } from 'vue-i18n';
import { storeToRefs } from 'pinia';
import { PrimaryButton, LinkButton, NoticeBar, NoticeBarTypes, IconButton } from '@thunderbirdops/services-ui';
import { deepClone, enumToObject } from '@/utils';
import { callKey } from '@/keys';
import { SettingsSections } from '@/definitions';
import { Alert, PydanticException, SubscriberResponse } from '@/models';
import { useUserStore } from '@/stores/user-store';
import { useCalendarStore } from '@/stores/calendar-store';
import { useScheduleStore } from '@/stores/schedule-store';
import { createSettingsStore } from '@/stores/settings-store';
import { PhX } from '@phosphor-icons/vue';
import { useExternalConnectionsStore } from '@/stores/external-connections-store';
import AsideNavButton from '@/components/AsideNavButton.vue';

// Page sections
import AccountSettings from './components/AccountSettings.vue';
import Preferences from './components/Preferences.vue';
import ConnectedApplications from './components/ConnectedApplications.vue';

// component constants
const call = inject(callKey);
const { t } = useI18n({ useScope: 'global' });
const route = useRoute();
const router = useRouter();

const sections = ref(enumToObject(SettingsSections));
const savingInProgress = ref(false);
const validationError = ref<Alert>(null);
const saveSuccess = ref<Alert>(null);

const userStore = useUserStore();
const calendarStore = useCalendarStore();
const scheduleStore = useScheduleStore();
const settingsStore = createSettingsStore(call);
const externalConnectionsStore = useExternalConnectionsStore();
const { currentState, initialState, isDirty } = storeToRefs(settingsStore);

const scrollToSection = (key: string) => {
  router.push({ name: route.name, hash: `#${key}` });
};

/**
 * If the user isn't setup, redirect them to account
 * @param view
 */
const redirectSetupUsers = (view: string) => {
  if (!view) {
    return;
  }
  if (view !== 'account') {
    router.replace({ name: 'settings', hash: `#accountSettings` });
  }
};

async function updatePreferences() {
  const obj = {
    username: userStore.data.username,
    name: currentState.value.displayName,
    timezone: currentState.value.defaultTimeZone,
    language: currentState.value.language,
    start_of_week: currentState.value.startOfWeek,
  };

  const originalValues = {
    username: userStore.data.username,
    name: userStore.data.name,
    timezone: userStore.data.settings.timezone,
    language: userStore.data.settings.language,
    start_of_week: userStore.data.settings.startOfWeek,
  };

  // Don't call the API if nothing hasn't changed
  if (JSON.stringify(obj) === JSON.stringify(originalValues)) {
    return false;
  }

  const { error }: SubscriberResponse = await call('me').put(obj).json();
  if (error.value) throw error.value;

  return true;
}

async function updateCalendarConnections() {
  const calendarPromises = [];

  Object.keys(currentState.value.changedCalendars).forEach((calendarId) => {
    const nCalendarId = parseInt(calendarId, 10);

    if (currentState.value.changedCalendars[calendarId]) {
      calendarPromises.push(calendarStore.connectCalendar(nCalendarId));
    } else {
      calendarPromises.push(calendarStore.disconnectCalendar(nCalendarId));
    }
  });

  await Promise.all(calendarPromises);
}

async function updateScheduleDefaultCalendar() {
  // It is possible for the first / default schedule not to exist at this point
  // (e.g. disconnecting all accounts and calendars and reconnecting a account)
  if (!scheduleStore.firstSchedule) {
    return;
  }

  const firstScheduleId = scheduleStore.firstSchedule.id;

  // Only make the request if the default calendar has been changed
  if (scheduleStore.firstSchedule.calendar_id !== currentState.value.defaultCalendarId) {
    await scheduleStore.updateSchedule(firstScheduleId, {
      ...scheduleStore.firstSchedule,
      calendar_id: currentState.value.defaultCalendarId,
    });
  }
}

async function updateCalendarColors() {
  const calendarPromises = [];

  Object.keys(currentState.value.changedCalendarColors).forEach((calendarId) => {
    const calendar = calendarStore.calendarById(parseInt(calendarId, 10));

    calendarPromises.push(
      calendarStore.updateCalendar({
        ...calendar,
        // TODO: API expects a complete calendar object but we were always sending
        // the password as empty before :thinking-face:
        password: '',
        color: currentState.value.changedCalendarColors[calendarId],
      })
    );
  });

  await Promise.all(calendarPromises);
}

function saveErrorMessage(error: unknown) {
  const response = error as (PydanticException & { message?: string }) | null;
  const detail = response?.detail;
  const message =
    typeof error === 'string'
      ? error
      : typeof detail === 'string'
        ? detail
        : (!Array.isArray(detail) && detail?.message) || response?.message;
  return typeof message === 'string' && message ? message : t('error.somethingWentWrong');
}

async function onSaveChanges() {
  clearNotices();
  savingInProgress.value = true;

  try {
    const preferencesSaved = await updatePreferences();
    try {
      await updateCalendarConnections();
      await updateScheduleDefaultCalendar();
      await updateCalendarColors();
    } catch (error) {
      // The preferences were already saved. Refresh them while preserving the calendar error.
      if (preferencesSaved) await userStore.profile().catch(() => {});
      throw error;
    }

    // Refresh the accepted locale after all save requests have finished.
    const { error: refreshError } = preferencesSaved
      ? await userStore.profile().catch((error: unknown) => ({ error }))
      : {};
    if (refreshError) {
      // All writes succeeded. Keep the saved form values if the refresh fails.
      initialState.value = { ...currentState.value, changedCalendars: {}, changedCalendarColors: {} };
      currentState.value = deepClone(initialState.value);
      validationError.value = { title: saveErrorMessage(refreshError) };
    } else {
      // Reload authoritative settings and reset the form's dirty state.
      calendarStore.$reset();
      settingsStore.$reset();
    }
    saveSuccess.value = { title: t('info.settingsSavedSuccessfully') };
  } catch (error) {
    validationError.value = { title: saveErrorMessage(error) };
  } finally {
    savingInProgress.value = false;
    window.scrollTo(0, 0);
  }
}

function clearNotices() {
  validationError.value = null;
  saveSuccess.value = null;
}

function onRevertChanges() {
  clearNotices();

  settingsStore.revertChanges();
}

onMounted(() => {
  if (!userStore?.data.isSetup) {
    // If we're not setup watch (and initially apply) the view param
    watch(
      () => route.params.view,
      (val) => {
        redirectSetupUsers(val as string);
      }
    );
    redirectSetupUsers(route.params.view as string);

    // Restrict settings to just the account settings
    sections.value = {
      accountSettings: SettingsSections.AccountSettings,
    };
  }
});
</script>

<script lang="ts">
export default {
  name: 'SettingsView',
};
</script>

<template>
  <div class="settings-page-container">
    <header>
      <h2>{{ t('label.settings') }}</h2>
    </header>

    <notice-bar v-if="isDirty" :type="NoticeBarTypes.Warning" class="notice-bar">
      {{ t('label.youHaveUnsavedChanges') }}

      <template #cta>
        <link-button @click="onRevertChanges" :disabled="savingInProgress">
          {{ t('label.revertChanges') }}
        </link-button>
        <primary-button @click="onSaveChanges" :disabled="savingInProgress" size="small">
          {{ t('label.saveChanges') }}
        </primary-button>
      </template>
    </notice-bar>

    <notice-bar v-if="validationError" class="notice-bar" :type="NoticeBarTypes.Critical">
      {{ validationError.title }}

      <template #cta>
        <icon-button @click="clearNotices" :title="t('label.close')">
          <ph-x />
        </icon-button>
      </template>
    </notice-bar>

    <notice-bar v-if="saveSuccess && !isDirty" class="notice-bar" :type="NoticeBarTypes.Success">
      {{ saveSuccess.title }}

      <template #cta>
        <icon-button @click="clearNotices" :title="t('label.close')">
          <ph-x />
        </icon-button>
      </template>
    </notice-bar>

    <div class="main-container">
      <!-- sidebar navigation -->
      <aside>
        <aside-nav-button
          v-for="(_, key) in sections"
          :key="key"
          :label="t('heading.' + key)"
          :show-warning="key === 'connectedApplications' && externalConnectionsStore.hasUnhealthyConnections"
          :test-id="'settings-' + key + '-settings-btn'"
          @click="scrollToSection(key)"
        />
      </aside>

      <!-- content -->
      <div class="page-content" :class="{ 'is-dirty': isDirty }">
        <section id="accountSettings">
          <account-settings />
        </section>

        <section id="preferences">
          <preferences />
        </section>

        <section id="connectedApplications">
          <connected-applications />
        </section>
      </div>
    </div>

    <div class="footer-save-panel" v-if="isDirty">
      <link-button @click="onRevertChanges" :disabled="savingInProgress">
        {{ t('label.revertChanges') }}
      </link-button>
      <primary-button @click="onSaveChanges" :disabled="savingInProgress">
        {{ t('label.saveChanges') }}
      </primary-button>
    </div>
  </div>
</template>

<style scoped>
@import '@/assets/styles/custom-media.pcss';

:deep(.base.link.filled) {
  font-size: 0.75rem;
  color: var(--colour-ti-secondary);
}

header {
  h2 {
    font-family: metropolis;
    font-size: 2.25rem;
    color: var(--colour-ti-base);
    margin-block-end: 1.5rem;
  }
}

section {
  border-radius: 24px;
  padding: 2rem 1.5rem;
  align-self: flex-start;
  background-color: var(--colour-surface-base);
  box-shadow: 4px 4px 16px 0 rgba(0, 0, 0, 0.04);
  margin-block-end: 2rem;
}

.notice-bar {
  margin-block-end: 2rem;
  position: sticky;
  top: 5rem;
  z-index: 50;

  .btn-close {
    height: 2.375rem;
    width: 2.375rem;
  }
}

.main-container {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 2rem;
  color: var(--colour-ti-secondary);

  aside {
    display: flex;
    flex-direction: column;
    gap: 1rem;
    flex-shrink: 0;
  }
}

.footer-save-panel {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 1rem;
  margin-block-end: 2rem;
}

@media (--md) {
  .settings-page-container {
    width: 100%;
    max-width: 969px;
    margin: 0 auto;
  }

  .main-container {
    display: flex;
    flex-direction: row;
    gap: 2rem;

    aside {
      display: flex;
      flex-direction: column;
      gap: 1rem;
      width: 268px;
    }

    .page-content {
      flex-grow: 1;
    }
  }
}
</style>
