import { expect, type Page, type Locator } from '@playwright/test';

import {
  APPT_BOOKINGS_PAGE,
  APPT_DASHBOARD_MONTH_PAGE,
  TIMEOUT_3_SECONDS,
} from '../const/constants';
import { convertSlotToTimeZone } from '../utils/timezone';


export class DashboardPage {
  readonly page: Page;
  readonly testPlatform: String;
  readonly navBarDashboardBtn: Locator;
  readonly userMenuAvatar: Locator;
  readonly logOutMenuItem: Locator;
  readonly firstDayOfWeekMonthView: Locator;
  readonly nextMonthArrow: Locator;
  readonly pendingBookingRequestsLink: Locator;

  constructor(page: Page, testPlatform: string = 'desktop') {
    this.page = page;
    this.testPlatform = testPlatform;
    this.navBarDashboardBtn = this.page.getByRole('link', { name: 'Dashboard' });
    this.userMenuAvatar = this.page.locator('.avatar regular');
    this.logOutMenuItem = this.page.getByTestId('user-nav-logout-menu');
    this.firstDayOfWeekMonthView = this.page.locator('.calendar-month__week-day-name').first();
    this.nextMonthArrow = this.page.locator('[data-icon="chevron-right"]');
    this.pendingBookingRequestsLink = this.page.getByTestId('link-pending-requests');
  }

  /**
   * Navigate to the bookings page so we can see all of our bookings
   */
  async gotoBookings() {
    // go to bookings page and set filter in URL to show confirmed only
    await this.page.goto(APPT_BOOKINGS_PAGE);
  }
 
  /**
   * Given a requested booking's time slot reference, verify that a corresponding event exists
   * in the host account's list of bookings.
   * @param selectedSlot String containing date time of the requested slot (format 'event-2026-01-23 17:00')
   * as provided from the bookee page (dom element of the requested time slot)
   * @param bookeeTimeZone IANA timezone the public booking page displayed the slot in
   */
  async verifyEventCreated(selectedSlot: string, bookeeTimeZone: string) {
    // now wait a max of 2 minutes for the newly request appt to appear in the dashboard pending appts list
    await expect(async () => {
      await this.gotoBookings();
      await this.page.waitForTimeout(TIMEOUT_3_SECONDS);

      // The bookings list renders in the host's profile timezone, which the app reloads from the
      // server on every page load, so read it back rather than trying to override it.
      const hostTimeZone: string = await this.page.evaluate(
        () => JSON.parse(localStorage.getItem('tba/user') ?? '{}')?.settings?.timezone,
      );

      // the selected slot is received as 'event-2026-01-23 17:00' in the bookee's timezone, but the bookings
      // page lists bookings as '01/23/2026, 5:00 PM' in the host's timezone; so convert it to match
      const selectedSlotFormattedDate = convertSlotToTimeZone(selectedSlot, bookeeTimeZone, hostTimeZone);

      // now our selected slot is in the same format we can seach for it on the pending bookings list
      console.log(
        `searching bookings list for event: ${selectedSlotFormattedDate} (${bookeeTimeZone} -> ${hostTimeZone})`,
      );
      const apptLocator = this.page.getByRole('button', { name: selectedSlotFormattedDate });

      // Wait for asynchronous booking propagation to put the event in the DOM
      // before attempting to scroll it. On BrowserStack Android, scrolling a
      // locator that does not exist yet consumes the full action timeout on
      // every poll and can exhaust the enclosing test timeout prematurely.
      await expect(apptLocator).toBeVisible();
      await this.scrollIntoView(apptLocator);
    }).toPass({
      // Probe, wait 1s, probe, wait 2s, probe, wait 10s, probe, wait 10s, probe
      // ... Defaults to [100, 250, 500, 1000].
      intervals: [10_000, 10_000, 5_000],
      timeout: 120_000
    });
  }

  /**
   * Navigate to the dashboard month view
   */
  async gotoToDashboardMonthView() {
    await this.page.goto(APPT_DASHBOARD_MONTH_PAGE);
    await this.page.waitForTimeout(TIMEOUT_3_SECONDS);
  }

  /**
   * Scroll the given element into view. The reason why we do this here is because playright doesn't yet supported this on ios.
   */
  async scrollIntoView(targetElement: Locator, timeout: number = 10000) {
    if (!this.testPlatform.includes('ios')) {
      await targetElement.scrollIntoViewIfNeeded({ timeout: timeout });
    }
  }
}
