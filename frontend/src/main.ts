import { initializePageLocale } from '@/composables/page-locale';

// Services UI captures the document language at import time.
initializePageLocale();
void import('./mount-app');
