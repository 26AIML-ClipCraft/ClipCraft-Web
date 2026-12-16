import { expect, test } from '@playwright/test';
import { mockAuthApi } from './support/flows';

const email = 'minyeong2675@gmail.com';

test('문의하기를 누르면 이메일로 문의하는 방법을 보여 준다', async ({ page }) => {
  await mockAuthApi(page, { signedIn: false });
  await page.goto('/');
  await page.getByTestId('contact-link').scrollIntoViewIfNeeded();
  await page.getByTestId('contact-link').click();

  const modal = page.getByTestId('contact-modal');
  await expect(modal).toContainText(email);
  await expect(modal.getByRole('link', { name: '메일 앱으로 보내기' })).toHaveAttribute('href', new RegExp(`^mailto:${email}\\?subject=`));
  const gmail = modal.getByRole('link', { name: 'Gmail에서 쓰기' });
  await expect(gmail).toHaveAttribute('href', /^https:\/\/mail\.google\.com\/mail\/\?view=cm&fs=1&to=minyeong2675%40gmail\.com&su=/);
  await expect(gmail).toHaveAttribute('target', '_blank');

  // 복사: 성공하면 알리고, 브라우저가 막으면 직접 선택하라고 안내한다.
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (text: string) => { (window as unknown as { copied: string }).copied = text; } } }));
  await modal.getByRole('button', { name: '이메일 주소 복사' }).click();
  await expect(modal.getByRole('button', { name: '주소를 복사했어요' })).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { copied: string }).copied)).toBe(email);

  await page.keyboard.press('Escape');
  await expect(modal).toHaveCount(0);

  await page.getByTestId('contact-link').click();
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: () => Promise.reject(new Error('denied')) } }));
  await modal.getByRole('button', { name: '이메일 주소 복사' }).click();
  await expect(modal).toContainText('복사하지 못했어요');
  await modal.getByRole('button', { name: '닫기' }).click();
  await expect(modal).toHaveCount(0);

  await page.getByTestId('contact-link').click();
  await page.mouse.click(10, 10);
  await expect(modal).toHaveCount(0);
});
