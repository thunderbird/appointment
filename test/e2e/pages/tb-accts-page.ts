import { expect, type Page, type Locator } from '@playwright/test';
import { IOS_SAFARI_PROJECT, TB_ACCTS_EMAIL, TB_ACCTS_PWORD, TIMEOUT_1_SECOND, TIMEOUT_10_SECONDS, TIMEOUT_30_SECONDS } from '../const/constants';

export class TBAcctsPage {
  readonly page: Page;
  readonly signInHeaderText: Locator;
  readonly userAvatar: Locator;
  readonly emailInput: Locator;
  readonly passwordInput: Locator;
  readonly signInButton: Locator;
  readonly localDevEmailInput: Locator;
  readonly localDevpasswordInput: Locator;
  readonly localDevLoginContinueBtn: Locator;

  constructor(page: Page) {
    this.page = page;
    this.signInHeaderText = this.page.getByText('Sign in to your account');
    this.userAvatar = this.page.getByTestId('avatar-default');
    this.emailInput = this.page.getByTestId('username-input');
    this.passwordInput = this.page.getByTestId('password-input');
    this.signInButton = this.page.getByTestId('submit-btn');
    
    this.localDevEmailInput = this.page.getByTestId('login-email-input');
    this.localDevpasswordInput = this.page.getByTestId('login-password-input');
    this.localDevLoginContinueBtn = this.page.getByTestId('login-continue-btn');
  }

  /**
   * Sign in to TB Accounts using the provided email and password. We provide the playwright
   * test project name (i.e. 'android-chrome') as some actions differ on different mobile platforms.
   */
  async signIn(testProjectName: string = 'desktop') {
    console.log('signing in to TB Accounts');
    const isIosSafari = testProjectName === IOS_SAFARI_PROJECT;
    expect(isIosSafari ? process.env.TB_ACCTS_EMAIL : TB_ACCTS_EMAIL, 'getting TB_ACCTS_EMAIL env var').toBeTruthy();
    expect(isIosSafari ? process.env.TB_ACCTS_PWORD : TB_ACCTS_PWORD, 'getting TB_ACCTS_PWORD env var').toBeTruthy();
    await expect(this.emailInput).toBeVisible({ timeout: TIMEOUT_30_SECONDS });
    if (isIosSafari) {
      await this.emailInput.fill(TB_ACCTS_EMAIL);
      await this.passwordInput.fill(TB_ACCTS_PWORD);
      // Appointment readiness is checked by the caller after Keycloak submits.
      await this.signInButton.click({ timeout: TIMEOUT_10_SECONDS });
      return;
    }
    await this.emailInput.fill(String(TB_ACCTS_EMAIL));
    await this.page.waitForTimeout(TIMEOUT_1_SECOND);
    await this.passwordInput.fill(String(TB_ACCTS_PWORD));
    await this.page.waitForTimeout(TIMEOUT_1_SECOND);
    await this.page.waitForTimeout(TIMEOUT_1_SECOND);
    if (testProjectName.includes('android')) {
      // Filling the password can leave Android's soft keyboard over the
      // Sign In button, where it can intercept a tap. Wait for Keycloak to
      // enable the button, then focus and activate it with Enter. The caller
      // still waits for Appointment to validate the signed-in profile.
      await expect(this.signInButton).toBeEnabled();
      await this.signInButton.press('Enter');
    } else {
      await this.signInButton.click({ timeout: TIMEOUT_10_SECONDS });
    }
    await this.page.waitForTimeout(TIMEOUT_10_SECONDS);
  }

  /**
   * Sign in when running Appointment on the local dev stack and not using TB Accounts OIDC; just local password
   */
  async localApptSignIn() {
    await expect(this.localDevEmailInput).toBeVisible({ timeout: TIMEOUT_30_SECONDS });
    await expect(this.localDevLoginContinueBtn).toBeVisible();
    expect(TB_ACCTS_EMAIL, 'getting TB_ACCTS_EMAIL env var').toBeTruthy();
    await this.localDevEmailInput.fill(TB_ACCTS_EMAIL);
    await this.page.waitForTimeout(TIMEOUT_1_SECOND);
    await this.localDevpasswordInput.fill(TB_ACCTS_PWORD);
    await this.page.waitForTimeout(TIMEOUT_1_SECOND);
    await this.localDevLoginContinueBtn.click();
    await this.page.waitForTimeout(TIMEOUT_10_SECONDS);
  }
}
