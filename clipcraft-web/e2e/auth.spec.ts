import { expect, test, type BrowserContext, type Page } from '@playwright/test';
import { mockAuthApi } from './support/flows';

test('landing to login to workspace flow works', async ({ page }) => {
  await mockAuthApi(page, { signedIn: false });
  await page.goto('/');

  await expect(page.getByAltText('ClipCraft').first()).toBeVisible();
  // 로그인하지 않았으면 편집을 시작하는 버튼은 없고 로그인 버튼만 보인다.
  await expect(page.getByRole('button', { name: '지금 시작하기' })).toHaveCount(0);

  await page.getByTestId('login-link').click();
  await expect(page).toHaveURL(/\/login$/);

  await page.getByTestId('email-input').fill('qa@example.com');
  await page.getByTestId('password-input').fill('Password123');
  await page.getByTestId('login-submit-button').click();

  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByRole('heading', { name: '내 프로젝트' })).toBeVisible();
});

test('wrong password shows an error and stays on login', async ({ page }) => {
  await mockAuthApi(page, { signedIn: false });
  await page.goto('/login');

  await page.getByTestId('email-input').fill('qa@example.com');
  await page.getByTestId('password-input').fill('wrong');
  await page.getByTestId('login-submit-button').click();

  await expect(page.getByText('이메일 또는 비밀번호가 올바르지 않습니다')).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
});

test('private pages send signed-out visitors to the login screen', async ({ page }) => {
  await mockAuthApi(page, { signedIn: false });
  await page.goto('/workspace');
  await expect(page).toHaveURL(/\/auth|\/login/);
});

async function logIn(page: Page, { remember, beforeSubmit }: { remember: boolean; beforeSubmit?: () => Promise<void> }) {
  await page.goto('/login');
  await page.getByTestId('email-input').fill('qa@example.com');
  await page.getByTestId('password-input').fill('Password123');
  const checkbox = page.getByRole('checkbox', { name: '로그인 상태 유지' });
  await expect(checkbox).toBeChecked();
  if (!remember) await page.getByText('로그인 상태 유지').click();
  await beforeSubmit?.();
  await page.getByTestId('login-submit-button').click();
  await expect(page).toHaveURL(/\/workspace$/);
}

/** [localStorage, sessionStorage]에 리프레시 토큰이 있는지 */
const storedIn = (page: Page) => page.evaluate(() => [localStorage, sessionStorage].map((storage) => storage.getItem('auth-refresh-token') !== null));

async function openNewTab(context: BrowserContext) {
  const tab = await context.newPage();
  await mockAuthApi(tab, { signedIn: false });
  await tab.goto('/workspace');
  return tab;
}

test('로그인 상태 유지를 끄면 이 탭에서만 로그인된다', async ({ page, context }) => {
  await mockAuthApi(page, { signedIn: false });
  await logIn(page, { remember: false });
  expect(await storedIn(page)).toEqual([false, true]);

  // 같은 탭의 새로고침은 유지되고, 토큰을 갱신해도 브라우저에 남기지 않는다.
  await page.evaluate(() => sessionStorage.setItem('auth-access-expires-at', String(Date.now() + 1000)));
  const refreshed = page.waitForResponse('**/api/v1/auth/refresh');
  await page.reload();
  await refreshed;
  await expect(page.getByRole('heading', { name: '내 프로젝트' })).toBeVisible();
  expect(await storedIn(page)).toEqual([false, true]);

  // 새로 연 탭(탭을 닫았다 다시 들어온 것과 같다)은 로그인해야 한다.
  const tab = await openNewTab(context);
  await expect(tab).toHaveURL(/\/auth|\/login/);
});

test('로그인 상태 유지를 켜면 새 탭에서도 로그인돼 있다', async ({ page, context }) => {
  await mockAuthApi(page, { signedIn: false });
  await logIn(page, { remember: true });
  expect(await storedIn(page)).toEqual([true, false]);

  const tab = await openNewTab(context);
  await expect(tab.getByRole('heading', { name: '내 프로젝트' })).toBeVisible();
});

test('유지를 끄고 로그인하면 예전에 남긴 로그인은 지우고, 로그아웃하면 토큰이 남지 않는다', async ({ page }) => {
  await mockAuthApi(page, { signedIn: false });
  // 로그인 화면을 연 사이에 예전 로그인이 브라우저에 남아 있는 상황
  await logIn(page, { remember: false, beforeSubmit: () => page.evaluate(() => localStorage.setItem('auth-refresh-token', 'old-account')) });
  expect(await storedIn(page)).toEqual([false, true]);

  await page.locator('header button').last().click();
  await page.getByRole('button', { name: '로그아웃' }).click();
  await expect(page).toHaveURL(/\/auth|\/login/);
  expect(await storedIn(page)).toEqual([false, false]);
  await page.goto('/workspace');
  await expect(page).toHaveURL(/\/auth|\/login/);
});
