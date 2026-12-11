import { i18n, profileLocale, resolveLocale } from '@/composables/i18n';
import { isOidcAuth } from '@/composables/authSchemes';
import type { User } from '@/models';

export const USER_STORAGE_KEY = 'tba/user';

// Match the visitor booking and cancellation routes and auth transitions before the router loads.
const browserLocalePath = /^\/(?:user\/[^/]+(?:\/[^/]+)?|booking\/cancel\/[^/]+\/[^/]+|login|post-login(?:\/[^/]+)?|logout)\/?$/i;
const routerBase = import.meta.env.BASE_URL.replace(/\/$/, '');

function currentRoutePath(): string {
  return window.location.pathname.slice(routerBase.length) || '/';
}

export function pageLocale(path: string, preferred?: string | null): string {
  return resolveLocale(browserLocalePath.test(path) ? null : preferred);
}

function startupLocale(): string {
  const path = currentRoutePath();
  if (isOidcAuth && !browserLocalePath.test(path)) {
    try {
      const saved: User | null = JSON.parse(window.localStorage.getItem(USER_STORAGE_KEY) ?? 'null');
      if (saved?.accessToken) return pageLocale(path, profileLocale(saved.settings));
    } catch {
      // Storage may be unavailable or contain invalid data.
    }
  }
  return resolveLocale();
}

let loadedLocale: string;
let reloadScheduled = false;

export function initializePageLocale() {
  loadedLocale = startupLocale();
  i18n.locale.value = loadedLocale;
  document.documentElement.lang = loadedLocale;
}

export function syncPageLocale(path: string, preferred?: string | null, allowReload = true) {
  const locale = pageLocale(path, preferred);
  i18n.locale.value = locale;

  // Only reload when this URL will boot in the desired language. Otherwise a
  // stale or unwritable saved profile could cause a reload loop.
  if (allowReload && loadedLocale && locale !== loadedLocale && !reloadScheduled &&
      currentRoutePath() === path && startupLocale() === locale) {
    reloadScheduled = true;
    window.location.reload();
  }
  return reloadScheduled;
}
