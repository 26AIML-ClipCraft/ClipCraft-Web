import { expect, test } from '@playwright/test';
import { mockAuthApi, uploadSampleVideo } from './support/flows';

test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

test('touching the uploaded video releases the scenario input', async ({ page }) => {
  await mockAuthApi(page);
  await page.goto('/upload');
  await uploadSampleVideo(page);

  const input = page.getByTestId('scenario-input');
  await input.fill('재료 손질');
  await page.getByTestId('add-scenario-button').click();
  await expect(input).toBeFocused();

  // iOS처럼 누른 곳이 커서를 가져가지 않는 상황을 만들기 위해 pointerdown 이벤트만 보낸다.
  await page.locator('video').dispatchEvent('pointerdown');

  await expect(input).not.toBeFocused();
});
