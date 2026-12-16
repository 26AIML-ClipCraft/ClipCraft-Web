import { statSync } from 'node:fs';
import { expect, test, type Route } from '@playwright/test';
import { addScenarios, createProject, mockAnalysisApi, sampleVideoPath, uploadSampleVideo } from './support/flows';

test('업로드하는 동안 진행률이 보이고, 끝나면 분석으로 넘어간다', async ({ page }) => {
  await mockAnalysisApi(page);
  await createProject(page);

  // 영상을 네 조각으로 받고, 테스트가 허락할 때마다 한 조각씩 응답한다.
  const size = statSync(sampleVideoPath).size;
  const chunkSize = Math.ceil(size / 4);
  const waiting: Route[] = [];
  let received = 0;
  await page.route('**/api/v1/uploads**', async (route) => {
    if (route.request().method() === 'POST') {
      await route.fulfill({ status: 201, contentType: 'application/json', body: JSON.stringify({ data: { upload_id: 'up1', chunk_size: chunkSize } }) });
      return;
    }
    waiting.push(route);
  });
  const acceptChunk = async () => {
    await expect.poll(() => waiting.length).toBeGreaterThan(0);
    received = Math.min(size, received + chunkSize);
    await waiting.shift()!.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: { received } }) });
  };

  await uploadSampleVideo(page);
  await addScenarios(page);
  await page.getByTestId('analyze-start-button').click();

  const screen = page.getByTestId('loading-page');
  await expect(screen.getByText('영상 파일 업로드 중')).toBeVisible();
  await expect(screen.getByRole('heading', { name: '영상을 올리고 있어요' })).toBeVisible();
  await expect(screen.getByText(/영상을 서버로 보내는 중/)).toBeVisible();

  for (let index = 1; index <= 3; index += 1) {
    await acceptChunk();
    const percent = Math.floor((received / size) * 100);
    // 다음 조각을 보내는 중이라 서버가 받은 만큼 이상, 100% 미만이어야 한다.
    await expect.poll(async () => Number((await screen.getByText(/^\d+%$/).textContent())!.replace('%', ''))).toBeGreaterThanOrEqual(percent);
    await expect(screen.getByText('100%')).toHaveCount(0);
  }

  await acceptChunk();
  await expect(page).toHaveURL(/\/editor\/mock-job$/);
});

test('서버에 같은 영상이 있으면 확인만 하고 전송을 건너뛴다', async ({ page }) => {
  await mockAnalysisApi(page);
  await createProject(page);

  const size = statSync(sampleVideoPath).size;
  const calls: string[] = [];
  let analyze: Route | undefined;
  await page.route('**/api/v1/uploads**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^.*\/api\/v1\//, '');
    calls.push(`${request.method()} ${path}`);
    const data = path === 'uploads' ? { upload_id: 'up1', chunk_size: size, challenge: { nonce: 'ab'.repeat(32), ranges: [[0, size]] } } : { received: size };
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data }) });
  });
  // 분석 시작 응답을 잠시 붙잡아 건너뛴 화면을 확인한다.
  await page.route('**/analyze/jobs', async (route) => {
    analyze = route;
  });

  await uploadSampleVideo(page);
  await addScenarios(page);
  await page.getByTestId('analyze-start-button').click();

  const screen = page.getByTestId('loading-page');
  await expect(screen.getByText('업로드 건너뜀')).toBeVisible();
  await expect(screen.getByRole('heading', { name: '서버에 있는 영상이에요' })).toBeVisible();
  await expect.poll(() => analyze !== undefined).toBe(true);
  expect(calls).toEqual(['POST uploads', 'POST uploads/up1/proof']);

  await analyze!.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ status: 'success', job_id: 'mock-job' }) });
  await expect(page).toHaveURL(/\/editor\/mock-job$/);
});
