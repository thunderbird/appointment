// init localization
import { createI18n } from 'vue-i18n';

// language source files
import de from '@/locales/de.json';
import en from '@/locales/en.json';

const messages = {
  de, // German
  en, // English
};

/** Use a shipped catalog for a saved preference or the browser's first supported language. */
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
