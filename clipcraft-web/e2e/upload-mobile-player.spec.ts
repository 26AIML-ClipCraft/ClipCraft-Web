import { expect, test } from '@playwright/test';
import { mockAuthApi, uploadSampleVideo } from './support/flows';

test.describe('touch device', () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  test('uploaded video uses the compact bottom controls instead of native ones', async ({ page }) => {
    await mockAuthApi(page);
    await page.goto('/upload');
    await uploadSampleVideo(page);

    await expect(page.locator('video')).not.toHaveAttribute('controls', /.*/);
    await expect(page.getByRole('slider', { name: '영상 위치' })).toBeVisible();
    await expect(page.getByRole('button', { name: '전체 화면' })).toBeVisible();
  });
});

test('desktop keeps the native video controls', async ({ page }) => {
  await mockAuthApi(page);
  await page.goto('/upload');
  await uploadSampleVideo(page);

  await expect(page.locator('video')).toHaveAttribute('controls', '');
});
