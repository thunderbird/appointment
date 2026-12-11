// init localization
import { createI18n } from 'vue-i18n';

import en from '@/locales/en.json';
import type { UserConfig } from '@/models';

const imported = import.meta.glob<Record<string, typeof en>>('../locales/generated.json', {
  eager: true,
  import: 'default',
});
const messages = { ...imported['../locales/generated.json'], en };

/** Only profiles obtained from Keycloak can supply a stored language preference. */
export const profileLocale = (settings?: UserConfig): string | null => {
  return settings?.localeSource === 'keycloak' ? settings.language ?? null : null;
};

/** Use a shipped catalog for a profile preference or the browser's first supported language. */
export const resolveLocale = (preferred?: string | null): string => {
  const supported = Object.keys(messages);
  for (const candidate of [preferred, ...(navigator.languages ?? []), navigator.language]) {
    if (typeof candidate !== 'string') continue;
    let tag = candidate.trim().replaceAll('_', '-').toLowerCase();
    if (!/^[a-z]{1,8}(?:-[a-z0-9]{1,8})*$/.test(tag)) continue;
    while (tag) {
      const locale = supported.find((value) => value.toLowerCase() === tag);
      if (locale) return locale;
      tag = tag.includes('-') ? tag.slice(0, tag.lastIndexOf('-')) : '';
    }
  }
  return 'en';
};

const instance = createI18n({
  legacy: false,
  globalInjection: true,
  locale: resolveLocale(),
  fallbackLocale: 'en',
  messages,
});

export default instance;
export const i18n = instance.global;
export type i18nType = typeof i18n.t;
