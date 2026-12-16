import path from 'node:path';
import { expect, test } from '@playwright/test';
import { addScenarios, createProject, mockAnalysisApi } from './support/flows';

const longVideo = path.join(process.cwd(), 'e2e/fixtures/long.mp4');

test('영상 크기를 늦게 알려 주는 브라우저에서도 자막이 그려진다', async ({ page }) => {
  await mockAnalysisApi(page);
  await createProject(page);
  await page.locator('input[type="file"]').setInputFiles(longVideo);
  await expect(page.getByText('long.mp4')).toBeVisible();
  await addScenarios(page);

  // 편집 화면부터: 일부 Safari처럼 메타데이터를 읽은 직후에는 크기가 0이고, 나중에 resize 이벤트로 알려 주는 상황을 만든다.
  await page.evaluate(() => {
    for (const name of ['videoWidth', 'videoHeight'] as const) {
      const original = Object.getOwnPropertyDescriptor(HTMLVideoElement.prototype, name)!;
      Object.defineProperty(HTMLVideoElement.prototype, name, {
        configurable: true,
        get(this: HTMLVideoElement) {
          return (window as { sizeReady?: boolean }).sizeReady ? original.get!.call(this) : 0;
        },
      });
    }
  });
  await page.getByTestId('analyze-start-button').click();
  await expect(page).toHaveURL(/\/editor\/mock-job$/);
  const video = page.locator('video');
  await expect.poll(() => video.evaluate((element: HTMLVideoElement) => element.readyState)).toBeGreaterThanOrEqual(1);

  // 첫 클립 시작(12초)에 자막을 하나 만든다.
  await page.getByTestId('result-card').first().click();
  await video.click(); // 재생을 멈춘다
  await page.getByTestId('subtitle-track-toggle').click();
  const track = page.locator('[data-cue-track]');
  const box = (await track.boundingBox())!;
  await track.dblclick({ position: { x: box.width * (13 / 90), y: box.height / 2 } });
  await page.getByRole('tab', { name: /자막/ }).click();
  await page.getByRole('textbox', { name: '자막 1', exact: true }).fill('늦게 온 크기에도 보이는 자막');
  const overlay = video.locator('xpath=..').getByText('늦게 온 크기에도 보이는 자막');
  await expect(overlay).toHaveCount(0); // 크기를 모르는 동안에는 그릴 수 없다

  await video.evaluate((element) => {
    (window as { sizeReady?: boolean }).sizeReady = true;
    element.dispatchEvent(new Event('resize'));
  });

  await expect(overlay).toBeVisible();
});
