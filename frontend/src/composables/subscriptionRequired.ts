import { config } from '@/config';

/** Error id the API returns when a signed-in user isn't entitled to use Appointment. */
export const SUBSCRIPTION_REQUIRED = 'SUBSCRIPTION_REQUIRED';

/**
 * The Thunderbird Accounts subscribe page, which lives on the same origin as the account dashboard.
 * Returns null if the dashboard url isn't configured.
 */
export const getSubscribeUrl = (): string | null => {
  const dashboardUrl = config.tbAccountDashboardUrl;
  if (!dashboardUrl) {
    return null;
  }

  try {
    return new URL('/subscribe', dashboardUrl).href;
  } catch {
    return null;
  }
};
