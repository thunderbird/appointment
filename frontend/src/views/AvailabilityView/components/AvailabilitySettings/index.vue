<script setup lang="ts">
import { computed } from 'vue';
import { storeToRefs } from 'pinia';
import { useI18n } from 'vue-i18n';
import { BubbleSelect, TextInput, SwitchToggle, CheckboxInput } from '@thunderbirdops/services-ui';
import { useIsoWeekdays } from '@/composables/dayjs';
import { useAvailabilityStore } from '@/stores/availability-store';
import { useCalendarStore } from '@/stores/calendar-store';
import { Availability, SelectOption } from '@/models';

import AvailabilityCalendarSelect from './components/AvailabilityCalendarSelect.vue';
import AvailabilityMinimumNoticePill from './components/AvailabilityMinimumNoticePill.vue';
import AvailabilityBookingWindowPill from './components/AvailabilityBookingWindowPill.vue';
import AvailabilityTimezoneSelect from './components/AvailabilityTimezoneSelect.vue';
import AvailabilitySelect from './components/AvailabilitySelect.vue';

const { t } = useI18n();
const isoWeekdays = useIsoWeekdays();

const availabilityStore = useAvailabilityStore();
const calendarStore = useCalendarStore();

const { connectedCalendars } = storeToRefs(calendarStore);
const { currentState } = storeToRefs(availabilityStore);

const isBookable = computed({
  get: () => currentState.value.active,
  set: (value) => {
    availabilityStore.$patch({ currentState: { active: value } });
  },
});

// The database stores a boolean, if booking requests should have manual confirmation. However, since we offer
// an "automatic confirmation" toggle in the UI, we need to negate the value from the database here.
const autoConfirmBookings = computed({
  get: () => !currentState.value.booking_confirmation,
  set: (value) => {
    availabilityStore.$patch({ currentState: { booking_confirmation: !value } });
  },
});

const startTime = computed({
  get: () => currentState.value.start_time,
  set: (value) => {
    availabilityStore.$patch({ currentState: { start_time: value } });
  },
});

const endTime = computed({
  get: () => currentState.value.end_time,
  set: (value) => {
    availabilityStore.$patch({ currentState: { end_time: value } });
  },
});

const weekDays = computed({
  get: () => currentState.value.weekdays,
  set: (value) => {
    availabilityStore.$patch({ currentState: { weekdays: value } });
  },
});

const scheduleDayOptions = computed<SelectOption[]>(() => isoWeekdays.value.map((day) => ({
  label: day.short.toUpperCase(),
  value: day.iso,
})));

const useCustomAvailabilities = computed({
  get: () => currentState.value.use_custom_availabilities,
  set: (value) => {
    availabilityStore.$patch({ currentState: { use_custom_availabilities: value } });
  },
});

const slotDuration = computed({
  get: () => currentState.value.slot_duration,
  set: (value) => {
    availabilityStore.$patch({ currentState: { slot_duration: value } });
  },
});

function onAvailabilitySelectUpdated(availabilities: Availability[]) {
  /* Create a single array of availabilities from the list grouped by day of week
     Only take valid availabilities and filter placeholder availabilities out */
  const validAvailabilities = availabilities.map((a) => ({ ...a, schedule_id: currentState.value.id }));
  availabilityStore.$patch({ currentState: { availabilities: validAvailabilities } });
}
</script>

<script lang="ts">
export default {
  name: 'AvailabilitySettings',
};
</script>

<template>
  <header>
    <h2>{{ t('heading.setYourAvailability') }}</h2>
    <switch-toggle
      class="toggle-bookable"
      name="active"
      no-legend
      :label="isBookable ? t('label.youAreBookable') : t('label.youAreNotBookable')"
      v-model="isBookable"
      :title="t('label.activateSchedule')"
      data-testid="availability-set-availability-toggle"
      :disabled="!connectedCalendars.length"
    />
  </header>

  <div class="fields-container">
    <!-- Booking to (calendars) -->
    <div>
      <div class="booking-to-calendar-container">
        <availability-calendar-select />
        <availability-timezone-select />
      </div>

      <!-- Automatically confirm booking checkbox -->
      <checkbox-input
        name="availability-automatically-confirm"
        :label="t('label.automaticallyConfirmBookingsIfTimeIsAvailable')"
        data-testid="availability-automatically-confirm-checkbox"
        v-model="autoConfirmBookings"
        v-bind="currentState.active ? {} : { disabled: true }"
      />
    </div>

    <!-- Available days and times -->
    <div class="available-days-and-times-container">
      <div>
        <h3>{{ t('label.availableDaysAndTimes') }}</h3>

        <div class="custom-availability-toggle">
          <checkbox-input
            name="customizePerDay"
            :label="t('label.customizePerDay')"
            v-model="useCustomAvailabilities"
            v-bind="currentState.active ? {} : { disabled: true }"
          />
        </div>

        <bubble-select
          v-if="!useCustomAvailabilities"
          v-model="weekDays"
          :options="scheduleDayOptions"
          :required="false"
          :disabled="!currentState.active"
        />

        <!-- Availability with customization -->
        <template v-if="useCustomAvailabilities">
          <availability-select
            :options="scheduleDayOptions"
            :availabilities="currentState.availabilities"
            :start-time="startTime"
            :end-time="endTime"
            :slot-duration="slotDuration"
            :required="true"
            v-model="weekDays"
            @update="onAvailabilitySelectUpdated"
            :disabled="!currentState.active"
          />
        </template>
      </div>

      <!-- Availability without customization -->
      <div v-if="!useCustomAvailabilities" class="availability-times-container">
        <text-input
          type="time"
          name="start_time"
          class="time-text-input"
          v-model="startTime"
          :disabled="!currentState.active"
        >
          {{ t('label.startTime') }}
        </text-input>

        <span class="to-span">{{ t('label.to') }}</span>

        <text-input
          type="time"
          name="end_time"
          class="time-text-input"
          v-model="endTime"
          :disabled="!currentState.active"
        >
          {{ t('label.endTime') }}
        </text-input>
      </div>
    </div>

    <div class="segmented-controls-container">
      <!-- Minimum notice -->
      <availability-minimum-notice-pill />

      <!-- Booking window -->
      <availability-booking-window-pill />
    </div>
  </div>
</template>

<style scoped>
header {
  font-family: metropolis;
  font-size: 1.5rem;
  margin-block-end: 1.5rem;
  color: var(--colour-ti-highlight);

  .toggle-bookable {
    font-family: Inter;
    color: var(--colour-ti-base);
  }

  .toggle-bookable.component-container {
    font-size: 1rem;
    gap: 0.5rem;
    flex-direction: row-reverse;
    justify-content: flex-end;
  }
}

h2 {
  font-size: 1.5rem;
  margin-block-end: 2.25rem;
}

h3 {
  font-size: 1rem;
  font-weight: 600;
  color: var(--colour-ti-secondary);
  margin-block-end: 0.5rem;
}

.fields-container {
  display: flex;
  flex-direction: column;
  gap: 3rem;
  color: var(--colour-ti-secondary);

  .booking-to-calendar-container {
    display: inline-flex;
    gap: 1rem;
    margin-block-end: 1.5rem;
    width: 100%;
    flex-wrap: wrap;
  }

  .available-days-and-times-container {
    display: flex;
    flex-direction: column;
    gap: 1.5rem;
    width: 100%;
    max-width: 356px;

    .custom-availability-toggle {
      margin-bottom: 1rem;
    }
  }

  .user-timezone-container {
    display: flex;
    align-items: center;
    gap: 1rem;
  }

  .availability-times-container {
    display: flex;
    align-items: center;
    gap: 1rem;
    flex-wrap: wrap;

    .time-text-input {
      max-width: 172px;
      width: 100%;
    }

    .to-span {
      font-size: 0.8125rem;
      color: var(--colour-ti-muted);
      margin-block-start: 1.5rem;
    }
  }

  .segmented-controls-container {
    display: flex;
    flex-direction: row;
    flex-wrap: wrap;
    gap: 1.5rem;
  }
}

:deep(.bubble-list) {
  flex-wrap: wrap;
}
</style>
