import { expect, test, type Page } from '@playwright/test';
import { mockAuthApi, runAnalysisFlow } from './support/flows';

type Saved = { analysis?: unknown; editor?: { segments: unknown[]; subtitleSets: { voice: unknown[] } }; job_id?: string };

/** 프로젝트 편집 상태 저장·조회를 메모리로 대신한다. */
async function mockStateApi(page: Page) {
  const server = { saved: {} as Saved, puts: [] as Saved[], failReads: false };
  await page.route('**/api/v1/projects/*/state', async (route) => {
    const request = route.request();
    if (request.method() === 'PUT') {
      const body = request.postDataJSON() as Saved;
      server.puts.push(body);
      Object.assign(server.saved, body);
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: {} }) });
    }
    if (server.failReads) return route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ error: { message: 'x' } }) });
    const data = { project: { id: 'p1', title: 't', preview_url: 'x' }, analysis: server.saved.analysis ?? null, editor: server.saved.editor ?? null, job_id: server.saved.job_id ?? null, video: { name: 'sample.mp4', url: '/e2e-video.mp4', path: '/tmp/mock-source.mp4' } };
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data }) });
  });
  return server;
}

async function openEditorWithSavedWork(page: Page) {
  await mockAuthApi(page); // 아래 상태 mock이 이보다 먼저 적용되도록 공통 mock을 먼저 건다.
  const server = await mockStateApi(page);
  await runAnalysisFlow(page);
  await expect(page).toHaveURL(/\/editor\/mock-job$/);
  await page.getByTestId('result-delete').first().click();
  await expect.poll(() => server.saved.editor?.segments.length).toBe(2);
  // 그 뒤에 만든 자막이 서버에 저장돼 있다고 친다.
  server.saved.editor!.subtitleSets.voice = [{ id: 1, start: 1, end: 3, text: '저장해 둔 자막' }];
  server.puts.length = 0;
  return server;
}

test('분석 직후의 편집 화면을 새로고침해도 저장한 편집과 자막이 남는다', async ({ page }) => {
  const server = await openEditorWithSavedWork(page);

  await page.reload();

  await expect(page).toHaveURL(/\/workspace\/p1$/);
  await expect(page.getByTestId('result-card')).toHaveCount(2);
  await expect(page.getByTestId('subtitle-track-toggle')).toContainText('1');
  await page.waitForTimeout(1500); // 자동 저장(1초)이 지나도 덮어쓰지 않는다
  expect(server.saved.editor!.segments).toHaveLength(2);
  expect(server.saved.editor!.subtitleSets.voice).toHaveLength(1);
});

test('저장한 편집을 확인하지 못하면 덮어쓰지 않고 알린다', async ({ page }) => {
  const server = await openEditorWithSavedWork(page);
  server.failReads = true;

  await page.reload();

  await expect(page.getByText('프로젝트를 불러오지 못했어요.')).toBeVisible();
  await page.waitForTimeout(1500);
  expect(server.puts).toHaveLength(0);
});

test('아직 저장된 것이 없으면 새로고침해도 분석 결과로 편집 화면을 연다', async ({ page }) => {
  const server = await openEditorWithSavedWork(page);
  server.saved = {};

  await page.reload();

  await expect(page).toHaveURL(/\/editor\/mock-job$/);
  await expect(page.getByTestId('result-card')).toHaveCount(3);
});
