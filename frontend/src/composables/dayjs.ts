import { App, computed, MaybeRef, unref, watch } from 'vue';
import dayjs from 'dayjs';
import advancedFormat from 'dayjs/plugin/advancedFormat';
import duration from 'dayjs/plugin/duration';
import isBetween from 'dayjs/plugin/isBetween';
import isoWeek from 'dayjs/plugin/isoWeek';
import isToday from 'dayjs/plugin/isToday';
import localeData from 'dayjs/plugin/localeData';
import localizedFormat from 'dayjs/plugin/localizedFormat';
import minMax from 'dayjs/plugin/minMax';
import relativeTime from 'dayjs/plugin/relativeTime';
import utc from 'dayjs/plugin/utc';
import timezone from 'dayjs/plugin/timezone';
import weekday from 'dayjs/plugin/weekday';
import customParseFormat from 'dayjs/plugin/customParseFormat';
import 'dayjs/locale/de';
import 'dayjs/locale/fr';
import 'dayjs/locale/it';
import 'dayjs/locale/ja';
import { dayjsKey, tzGuessKey } from '@/keys';
import { useUserStore } from '@/stores/user-store';
import { i18n } from '@/composables/i18n';
import { arrayRotate } from '@/utils';

export type IsoWeekday = {
  iso: number;
  long: string;
  short: string;
  min: string;
};

export default function useDayJS(app: App<Element>, locale: MaybeRef<string>) {
  const stop = watch(() => unref(locale), (lang) => dayjs.locale(lang), { immediate: true, flush: 'sync' });
  app.onUnmount(stop);
  dayjs.extend(advancedFormat);
  dayjs.extend(duration);
  dayjs.extend(isBetween);
  dayjs.extend(isoWeek);
  dayjs.extend(isToday);
  dayjs.extend(localeData);
  dayjs.extend(localizedFormat);
  dayjs.extend(minMax);
  dayjs.extend(relativeTime);
  dayjs.extend(utc);
  dayjs.extend(timezone);
  dayjs.extend(weekday);
  dayjs.extend(customParseFormat);

  // Provide the configured dayjs instance as well es some helper functions
  app.provide(dayjsKey, dayjs);
  app.provide(tzGuessKey, dayjs.tz.guess());
}

// Day.js numbers Sunday as 0. Appointment stores ISO weekdays, where Sunday is 7.
export function useIsoWeekdays() {
  const user = useUserStore();
  return computed<IsoWeekday[]>(() => {
    const labels = dayjs().locale(i18n.locale.value).localeData();
    const start = user.data.settings.startOfWeek ?? (labels.firstDayOfWeek() || 7);
    return arrayRotate([1, 2, 3, 4, 5, 6, 7], 1 - start).map((iso) => ({
      iso,
      long: labels.weekdays()[iso % 7],
      short: labels.weekdaysShort()[iso % 7],
      min: labels.weekdaysMin()[iso % 7],
    }));
  });
}
