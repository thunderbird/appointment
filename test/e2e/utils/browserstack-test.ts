import { stripVTControlCharacters } from 'node:util';
import { test as base, type Page, type TestInfo } from '@playwright/test';
import { IOS_SAFARI_PROJECT } from '../const/constants';
import { getTestPlatform } from './utils';

const useIosSessions = process.env.APPOINTMENT_BROWSERSTACK_IOS === '1';

function browserStackFailureReason({ error, status }: Pick<TestInfo, 'error' | 'status'>): string {
  // Send a summary to Automate. Full Playwright errors can contain credentials in call logs.
  let message = stripVTControlCharacters(error?.message ?? '');
  for (const value of [
    process.env.TB_ACCTS_EMAIL,
    process.env.TB_ACCTS_PWORD,
    process.env.APPT_DISPLAY_NAME,
    process.env.APPT_BOOKEE_NAME,
    process.env.APPT_BOOKEE_EMAIL,
    process.env.BROWSERSTACK_USERNAME,
    process.env.BROWSERSTACK_ACCESS_KEY,
  ]) {
    if (value) message = message.replaceAll(value, '[redacted]');
  }

  const summary = message.split(/\r?\n/).map(line => line.trim()).find(Boolean)
    ?.replace(/(?:https?|wss?):\/\/\S+/gi, '[url]').slice(0, 500);
  return summary || (status === 'timedOut' ? 'Playwright test timed out.' : 'Playwright test failed.');
}

async function setSessionMetadata(
  page: Page,
  command: { action: 'setSessionName'; arguments: { name: string } }
    | { action: 'setSessionStatus'; arguments: { status: 'passed' | 'failed'; reason?: string } },
) {
  try {
    // BrowserStack intercepts the executor argument and handles the command.
    await page.evaluate(() => {}, `browserstack_executor: ${JSON.stringify(command)}`);
  } catch {
    console.warn(`BrowserStack iOS reporting failed for ${command.action}.`);
  }
}

// Extend Playwright's built-in test only for the iOS npm scripts.
export const test = useIosSessions
  ? base.extend({
    page: async (
      { playwright, browserName, connectOptions, contextOptions, actionTimeout, navigationTimeout },
      use,
      testInfo,
    ) => {
      if (testInfo.project.name !== IOS_SAFARI_PROJECT || !connectOptions) {
        throw new Error('The iOS session fixture requires the BrowserStack ios-safari project.');
      }

      // The SDK normally reuses a remote session within a worker. Playwright
      // requests a new context per test, even when the tests run sequentially.
      // BrowserStack permits one context and page per real iOS session, so
      // every iPhone test starts a fresh connection.
      const browser = await playwright[browserName].connect(connectOptions.wsEndpoint, connectOptions);
      try {
        const context = await browser.newContext(contextOptions);
        try {
          context.setDefaultTimeout(actionTimeout);
          context.setDefaultNavigationTimeout(navigationTimeout);
          const page = await context.newPage();
          await setSessionMetadata(page, { action: 'setSessionName', arguments: { name: testInfo.title } });

          // Give Playwright the page. The fixture resumes after the test and its per-test hooks.
          await use(page);

          // Record the result while the fixture still owns an open iOS session.
          const status = testInfo.status === 'timedOut' ? 'failed' : testInfo.status;
          if (status === 'passed' || status === 'failed') {
            const reason = status === 'failed' ? browserStackFailureReason(testInfo) : undefined;
            await setSessionMetadata(page, { action: 'setSessionStatus', arguments: { status, reason } });
          }
        } finally {
          await context.close();
        }
      } finally {
        await browser.close();
      }
    },
  })
  : base;

/**
 * Register the cleanup shared by settings suites that run on desktop and
 * mobile. Each suite registers once in its outer describe so its tests share
 * the same page and browser cleanup rules.
 */
export function registerMobileTeardown() {
  // The dedicated BrowserStack iOS fixture owns a fresh session per test.
  // It reports the result while the page is open, then closes the context and
  // browser. Let that fixture handle cleanup in that order.
  if (useIosSessions) return;

  // Keep the suite in one group so the legacy iOS afterAll hook closes the
  // session after the last test. In fully parallel mode, the same worker can
  // run multiple groups from this suite and invoke afterAll between groups.
  test.describe.configure({ mode: 'default' });

  // Close the test page on SDK-managed real devices and local mobile viewports
  // so a test's tab is gone before the next test opens its page. Desktop uses
  // the standard Playwright fixtures for both page and browser cleanup.
  test.afterEach(async ({ page }, testInfo) => {
    if (getTestPlatform(testInfo.project.name) !== 'desktop') {
      await page.close();
    }
  });

  test.afterAll(async ({ browser }, testInfo) => {
    // Legacy iOS runs still close the SDK session at the end of the suite.
    // On Android, the SDK reuses the session and closes it at worker teardown.
    // Local mobile and desktop browsers also follow the worker lifecycle.
    const projectName = testInfo.project.name;
    if (getTestPlatform(projectName) === 'ios' && !projectName.toLowerCase().includes('view')) {
      await browser.close();
    }
  });
}
