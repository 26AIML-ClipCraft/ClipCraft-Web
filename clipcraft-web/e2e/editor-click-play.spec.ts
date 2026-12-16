import path from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { addScenarios, createProject, mockAnalysisApi } from './support/flows';

// 재생 위치를 옮겨 보려면 구간(12초·32초·52초)보다 긴 영상이 필요하다.
const longVideo = path.join(process.cwd(), 'e2e/fixtures/long.mp4');

const state = (page: Page) => page.locator('video').evaluate((video: HTMLVideoElement) => ({ paused: video.paused, time: video.currentTime }));
const expectPaused = (page: Page, paused: boolean) => expect.poll(async () => (await state(page)).paused).toBe(paused);
/** start초부터 재생 중인지 확인한다. 위치가 실제로 앞으로 가야 재생으로 친다. */
async function expectPlayingFrom(page: Page, start: number) {
  await expectPaused(page, false);
  await expect.poll(async () => (await state(page)).time).toBeGreaterThan(start + 0.2);
  expect((await state(page)).time).toBeLessThan(start + 8);
}

test.beforeEach(async ({ page }) => {
  await mockAnalysisApi(page);
  await createProject(page);
  await page.locator('input[type="file"]').setInputFiles(longVideo);
  await expect(page.getByText('long.mp4')).toBeVisible();
  await addScenarios(page);
  await page.getByTestId('analyze-start-button').click();
  await expect(page).toHaveURL(/\/editor\/mock-job$/);
  await expect.poll(() => page.locator('video').evaluate((video: HTMLVideoElement) => video.readyState)).toBeGreaterThanOrEqual(1);
});

test('영상을 누르면 재생되고 다시 누르면 멈춘다', async ({ page }) => {
  await expectPaused(page, true);
  await page.locator('video').click();
  await expectPaused(page, false);
  await page.locator('video').click();
  await expectPaused(page, true);
});

test('클립 목록을 누르면 그 구간으로 옮겨 재생하고, 재생 중에 다른 클립을 눌러도 이어서 재생한다', async ({ page }) => {
  const cards = page.getByTestId('result-card');
  await cards.nth(1).click();
  await expectPlayingFrom(page, 32);
  await cards.nth(0).click();
  await expectPlayingFrom(page, 12);
  // 같은 클립을 다시 누르면 처음부터
  await cards.nth(0).click();
  await expectPlayingFrom(page, 12);
});

test('클립에서 스페이스·엔터를 눌러도 그 구간부터 재생한다', async ({ page }) => {
  const cards = page.getByTestId('result-card');
  await cards.nth(2).focus();
  await page.keyboard.press('Space');
  await expectPlayingFrom(page, 52);
  await cards.nth(1).focus();
  await page.keyboard.press('Enter');
  await expectPlayingFrom(page, 32);
});

test('타임라인의 클립을 누르면 재생하고, 빈 곳·구간 손잡이·삭제는 재생하지 않는다', async ({ page }) => {
  const clip = page.locator('[data-clip]').nth(1);
  await clip.click();
  // 누른 위치(구간 가운데 36초 부근)부터 재생한다.
  await expectPlayingFrom(page, 34);

  const track = page.locator('[data-view-track]');
  const box = (await track.boundingBox())!;
  await track.click({ position: { x: box.width * 0.9, y: box.height / 2 } });
  await expectPaused(page, true);

  await page.getByTestId('segment-start-input').first().click();
  await page.waitForTimeout(500);
  expect((await state(page)).paused).toBe(true);

  await page.getByTestId('result-delete').first().click();
  await page.waitForTimeout(500);
  expect((await state(page)).paused).toBe(true);
});
