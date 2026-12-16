import { expect, test, type Page } from '@playwright/test';
import { DEFAULT_SUBTITLE_STYLE } from '../src/lib/subtitles';
import { mockAuthApi } from './support/flows';

const json = (body: unknown, status = 200) => ({ body: JSON.stringify(body), contentType: 'application/json', status });

const project = (id: string, title: string, exported: number | null) => ({
  id, title, status: exported === null ? 'editing' : 'completed', format: '9:16', source_duration_seconds: 90, exported_duration_seconds: exported,
  scene_count: 2, source_size_bytes: 1000, starred: false, preview_url: null, analysis_progress: null, version: 1,
  created_at: new Date().toISOString(), updated_at: new Date().toISOString(),
});

const segments = [
  { id: 2, start: 30, end: 38, title: '둘', scenario: '둘', score: 0.9 },
  { id: 1, start: 0, end: 10, title: '하나', scenario: '하나', score: 0.8 },
];

/** 내보낸 프로젝트 둘과 내보낸 적 없는 프로젝트 하나. 서버의 내보내기는 job.status를 바꿔 가며 흉내 낸다. */
async function openProjects(page: Page) {
  const server = { job: { status: 'running', progress: 50, error: null as string | null }, exports: [] as Record<string, unknown>[], puts: [] as Record<string, unknown>[], video: { name: 'source.mp4', url: null, path: '/tmp/mock-source.mp4' } as unknown };
  await mockAuthApi(page);
  const projects = [project('p1', 'trip/vlog', 25), project('p2', '다른 프로젝트', 12), project('p3', '내보낸 적 없음', null)];
  await page.route(/\/api\/v1\/projects(\?.*)?$/, (route) => route.fulfill(json({ data: projects, meta: { request_id: 't', total: 3 } })));
  await page.route('**/api/v1/projects/p1/state', (route) => {
    if (route.request().method() === 'PUT') {
      server.puts.push(route.request().postDataJSON());
      return route.fulfill(json({ data: { ...projects[0], ...route.request().postDataJSON() } }));
    }
    return route.fulfill(
      json({
        data: {
          project: projects[0], job_id: 'a', video: server.video,
          analysis: { segments: [segments[1]], amplitudes: [], barCount: 0, duration: 90 },
          editor: {
            deletedSegmentIds: [], extraSegments: [], segments,
            segmentEditSettings: [{ segmentId: 2, speed: 2, muted: true }],
            subtitleSets: { voice: [{ id: 1, start: 31, end: 33, text: '저장한 자막' }], scenario: [], active: 'voice' },
            subtitleStyle: DEFAULT_SUBTITLE_STYLE,
          },
        },
      }),
    );
  });
  await page.route('**/export/jobs', (route) => {
    server.exports.push(route.request().postDataJSON());
    return route.fulfill(json({ status: 'queued', job_id: 'job1' }));
  });
  await page.route('**/export/jobs/job1', (route) => route.fulfill(json(server.job)));
  await page.route('**/export/jobs/job1/download', (route) => route.fulfill({ status: 200, contentType: 'video/mp4', body: Buffer.from('video-bytes') }));
  await page.goto('/workspace');
  await expect(page.getByText('trip/vlog')).toBeVisible();
  return server;
}

const openMenu = (page: Page, index: number) => page.locator('div.justify-self-end > button').nth(index).click();
const menuItem = (page: Page, name: string) => page.getByRole('button', { name, exact: true });

for (const view of ['grid', 'list'] as const) {
  test(`${view}: 다운로드를 누르면 저장한 편집대로 영상을 만들어 내려받는다`, async ({ page }) => {
    const server = await openProjects(page);
    if (view === 'list') await page.locator('div.rounded-\\[9px\\] > button').nth(1).click();

    await openMenu(page, 0);
    const download = page.waitForEvent('download');
    await menuItem(page, '다운로드').click();
    await expect(page).toHaveURL(/\/workspace$/); // 프로젝트가 열리지 않는다
    await expect(page.getByTestId('download-status')).toContainText('영상 만드는 중… 45%');

    // 만드는 동안에는 다른 다운로드를 시작할 수 없다.
    await openMenu(page, 0);
    await expect(menuItem(page, '다운로드 중…')).toBeDisabled();
    await openMenu(page, 0);
    await openMenu(page, 1);
    await expect(menuItem(page, '다운로드')).toBeDisabled();
    await openMenu(page, 1);

    server.job = { status: 'success', progress: 100, error: null };
    expect((await download).suggestedFilename()).toBe('trip vlog.mp4');
    await expect(page.getByTestId('download-status')).toHaveCount(0);
    await expect(page.getByText('"trip/vlog" 다운로드를 시작했어요')).toBeVisible();
    expect(server.exports).toHaveLength(1);
    expect(server.exports[0]).toMatchObject({
      video_path: '/tmp/mock-source.mp4',
      segments: [{ start: 30, end: 38, speed: 2, muted: true }, { start: 0, end: 10, speed: 1, muted: false }],
      subtitle_cues: [{ start: 0.5, end: 1.5, text: '저장한 자막' }],
    });
    // 길이가 달라졌으므로(25초 → 14초) 목록의 값을 맞춘다.
    await expect.poll(() => server.puts).toEqual([{ exported_duration_seconds: 14 }]);
  });
}

test('내보낸 적 없는 프로젝트는 다운로드할 수 없다', async ({ page }) => {
  await openProjects(page);
  await openMenu(page, 2);
  await expect(menuItem(page, '다운로드')).toBeDisabled();
});

test('실패하면 이유를 알리고 다시 시도할 수 있다', async ({ page }) => {
  const server = await openProjects(page);
  server.job = { status: 'error', progress: 0, error: '인코딩 실패' };
  await openMenu(page, 0);
  await menuItem(page, '다운로드').click();
  await expect(page.getByText('다운로드에 실패했어요: 인코딩 실패')).toBeVisible();
  await expect(page.getByTestId('download-status')).toHaveCount(0);
  expect(server.puts).toHaveLength(0);

  server.video = null;
  await openMenu(page, 0);
  await menuItem(page, '다운로드').click();
  await expect(page.getByText('다운로드에 실패했어요: 저장된 영상이 없어요.')).toBeVisible();
  expect(server.exports).toHaveLength(1);
});
