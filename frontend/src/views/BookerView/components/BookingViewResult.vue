<script setup lang="ts">
import { computed, inject, onMounted, ref, useTemplateRef } from 'vue';
import { timeFormat } from '@/utils';
import { useI18n } from 'vue-i18n';
import { useRouter } from 'vue-router';
import { useUserStore } from '@/stores/user-store';

import { LinkButton, PrimaryButton } from '@thunderbirdops/services-ui';
import { apiUrlKey, callKey, dayjsKey } from '@/keys';
import { BookingResultState } from '@/definitions';
import { Appointment, Attendee, Slot } from '@/models';
import { PhArrowRight, PhDownloadSimple, PhConfetti } from '@phosphor-icons/vue';
import BookingCancelModal from './BookingCancelModal.vue';

const { t } = useI18n();
const router = useRouter();

const dj = inject(dayjsKey);
const apiUrl = inject(apiUrlKey);
const call = inject(callKey);
const user = useUserStore();

// component properties
interface Props {
  selectedEvent: Appointment & Slot;
  attendee: Attendee;
  state: BookingResultState;
  customHeading?: string; // Replaces the state heading as long as the booking isn't cancelled
  customDescription?: string; // Replaces the state description as long as the booking isn't cancelled
  openCancelModal?: boolean; // Shows the cancel modal right away if the booking can be cancelled
}
const props = defineProps<Props>();

const cancelModal = useTemplateRef('cancelModal');
const cancelled = ref(false);
const cancelLoading = ref(false);
const cancelError = ref('');

// A booking cancelled on this screen overrides the given state
const currentState = computed(() => (cancelled.value ? BookingResultState.Cancelled : props.state));
const isCancelled = computed(() => currentState.value === BookingResultState.Cancelled);

// Only bookings with a token can be cancelled by the bookee
const canCancel = computed(() => !isCancelled.value && !!props.selectedEvent.booking_tkn);

// Custom texts are neutral, so the success icon is only shown for default texts
const hasCustomHeading = computed(() => !isCancelled.value && !!props.customHeading);

const heading = computed(() => {
  if (hasCustomHeading.value) {
    return props.customHeading;
  }
  switch (currentState.value) {
    case BookingResultState.Requested:
      return t('info.bookingSuccessfullyRequested');
    case BookingResultState.Cancelled:
      return t('info.bookingSuccessfullyCancelled');
    default:
      return t('info.bookingSuccessfullyConfirmed');
  }
});

const description = computed(() => {
  if (!isCancelled.value && props.customDescription) {
    return props.customDescription;
  }
  switch (currentState.value) {
    case BookingResultState.Requested:
      return t('text.hostHasBeenNotified');
    case BookingResultState.Cancelled:
      return t('text.appointmentHasBeenCancelled');
    default:
      return t('text.timeHasBeenConfirmed', { email: props.attendee.email });
  }
});

const date = computed(() => {
  const start = dj(props.selectedEvent.start);
  return t('dateTime.bookingResult', {
    day: start.format('ddd'),
    date: start.format(t('dateTime.compactDate')),
    start: start.format(timeFormat()),
    end: start.add(props.selectedEvent.duration, 'minutes').format(timeFormat()),
    timezone: dj.tz.guess(),
  });
});

const downloadUrl = `${apiUrl}/apmt/serve/ics/${props.selectedEvent.slug}/${props.selectedEvent.id}`;

const showCancelModal = () => {
  cancelError.value = '';
  cancelModal.value?.show();
};

onMounted(() => {
  if (props.openCancelModal && canCancel.value) {
    showCancelModal();
  }
});

// Cancel the booking and switch to the cancelled state on success
const cancelBooking = async () => {
  cancelLoading.value = true;
  cancelError.value = '';

  const { data, error } = await call('schedule/public/availability/cancel')
    .put({ slot_id: props.selectedEvent.id, slot_token: props.selectedEvent.booking_tkn })
    .json();

  cancelLoading.value = false;

  if (error.value) {
    cancelError.value = data.value?.detail?.message ?? t('error.bookingCancelError');
    return;
  }

  cancelModal.value?.hide();
  cancelled.value = true;
};
</script>

<template>
  <div class="booking-details">
    <div class="heading" data-testid="booking-view-result-heading">
      <ph-confetti v-if="!isCancelled && !hasCustomHeading" />
      {{ heading }}
    </div>
    <p>{{ description }}</p>
    <div class="info">
      <div class="logo">
        <img src="@/assets/svg/appointment_calendar_logo.svg" :alt="t('label.appointmentCalendarLogo')" />
      </div>
      <div>
        {{ date }}
        <br />
        {{ t('text.virtualMeetingWith', { name: attendee.name }) }}
      </div>
    </div>
    <div v-if="!isCancelled" class="actions">
      <link-button :href="downloadUrl">
        <template #iconLeft>
          <ph-download-simple />
        </template>
        {{ t('label.downloadTheIcsFile') }}
      </link-button>
      <link-button v-if="canCancel" @click="showCancelModal" data-testid="booking-view-cancel-link">
        {{ t('label.needToCancel') }}
      </link-button>
    </div>
  </div>
  <booking-cancel-modal
    v-if="canCancel"
    ref="cancelModal"
    :loading="cancelLoading"
    :error-message="cancelError"
    @confirmed="cancelBooking"
    @dismiss-error="cancelError = ''"
  />
  <div class="appointment-call-out">
    <img src="@/assets/svg/appointment_logo.svg" :alt="t('label.appointmentLogo')" />
    <span class="tagline" v-text="t('app.tagline')"></span>
    <span class="description" v-text="t('app.description')"></span>
    <primary-button @click="router.push({ name: 'home' })">
      {{ user.authenticated ? t('label.dashboard') : t('label.subscribe') }}
      <template #iconRight>
        <ph-arrow-right weight="bold" />
      </template>
    </primary-button>
  </div>
</template>

<style scoped>
@import '@/assets/styles/custom-media.pcss';

.booking-details {
  border-radius: 1rem;
  padding: 2rem 1.5rem;
  max-width: 48rem;

  display: flex;
  flex-direction: column;
  gap: 1.5rem;

  background-color: var(--colour-surface-base);
  font-family: Inter, sans-serif;

  .heading {
    display: flex;
    align-items: center;
    gap: 0.5rem;

    color: var(--colour-ti-highlight);
    font-size: 1.5rem;
    text-transform: capitalize;

    svg {
      fill: var(--colour-ti-highlight);
    }
  }

  p {
    color: var(--colour-ti-base);
  }

  .info {
    display: flex;
    flex-direction: column;
    gap: 1.5rem;
    font-size: 1.25rem;
    color: var(--colour-ti-base);

    .logo {
      padding: 0.5rem;
      border-radius: 1rem;
      background-image: linear-gradient(#ffffff, #bee1fe);
      flex-shrink: 0;
      align-self: center;
    }
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 2rem;

    .base.link {
      padding: 0;
      color: var(--colour-ti-highlight);
      font-size: 0.75rem;
    }

    :deep(.base.link.filled) .icon,
    :deep(.base.link.filled) .icon svg {
      width: 16px !important;
      height: 16px !important;
    }
  }
}
@media (--sm) {
  .booking-details .info {
    flex-direction: row;
  }
}

.appointment-call-out {
  display: flex;
  flex-direction: column;
  gap: 1.5rem;
  justify-content: center;
  align-items: center;

  border-radius: 1rem;
  padding: 1.5rem 1.5rem 3.5rem;
  max-width: 23rem;

  background-image: radial-gradient(circle at bottom right, #336d71, #1b222e 85%);
  color: #f7f7f8;
  font-family: Inter, sans-serif;
  text-align: center;

  .tagline {
    font-size: 2rem;
    font-weight: 300;
    font-family: Metropolis, sans-serif;
  }

  .description {
    font-size: 0.875rem;
    color: #f7f7f8;
  }

  :deep(.base.primary.filled) {
    position: relative;
    z-index: 1;
    background-image: linear-gradient(161deg, #a0e1ff -26%, #2b8cdc 45%);
    color: var(--colour-ti-base-light);
    text-transform: uppercase;
    font-weight: 600;
    font-size: 0.8125rem;

    &::before {
      content: '';
      position: absolute;
      z-index: -1;
      width: calc(100% - 2px);
      height: calc(100% - 2px);
      background-image: linear-gradient(353deg, #1373d9 -36%, #58c9ff);
      border-radius: 0.5rem;
    }
  }
}
</style>
