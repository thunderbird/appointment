<script setup lang="ts">
import { inject, computed } from 'vue';
import { storeToRefs } from 'pinia';
import { useI18n } from 'vue-i18n';
import { dayjsKey } from '@/keys';
import { SelectOption } from '@/models';
import { useAvailabilityStore } from '@/stores/availability-store';
import { SegmentedControl } from '@thunderbirdops/services-ui';

const { t, locale } = useI18n();
const dj = inject(dayjsKey);

const availabilityStore = useAvailabilityStore();
const { currentState } = storeToRefs(availabilityStore);

const minimumNotice = computed({
  get: () => currentState.value.earliest_booking,
  set: (value) => {
    availabilityStore.$patch({ currentState: { earliest_booking: value } });
  },
});

const earliestOptions = computed<SelectOption[]>(() => [0, 0.5, 1, 2, 3, 4, 5].map((d) => {
  // Special case to avoid "in a few seconds"
  if (d === 0) {
    return {
      label: t('label.immediately'),
      value: 0,
    };
  }

  return {
    label: dj.duration(d, 'days').locale(locale.value).humanize(),
    value: d * 60 * 24,
  };
}));
</script>

<template>
  <segmented-control
    class="minimum-notice-segmented-control"
    v-model="minimumNotice"
    name="minimum-notice"
    :required="false"
    :legend="t('label.minimumNotice')"
    :options="earliestOptions"
    :disabled="!currentState.active"
  >
    {{ t('label.minimumNotice') }}
  </segmented-control>
</template>

<style>
.minimum-notice-segmented-control ul {
  font-size: 0.875rem;
  flex-wrap: wrap;

  li:first-child button {
    text-transform: capitalize;
  }
}
</style>
