import { expect, test } from '@playwright/test';
import type { Page } from '@playwright/test';
import { DEFAULT_SUBTITLE_STYLE } from '../src/lib/subtitles';
import { mockAuthApi } from './support/flows';

const json = (body: unknown) => ({ body: JSON.stringify(body), contentType: 'application/json', status: 200 });
const segment = { id: 1, start: 0, end: 8, title: '장면', scenario: '장면', score: 0.9 };

async function openEditorWithSubtitle(page: Page) {
  await mockAuthApi(page);
  await page.route('**/api/v1/projects/p1/**', (route) =>
    route.fulfill(
      json({
        data: {
          project: { id: 'p1', title: 'QA', preview_url: null },
          job_id: 'analysis-job',
          video: { url: '/mock-video.mp4', path: '/tmp/mock-source.mp4', name: 'source.mp4' },
          analysis: { segments: [segment], amplitudes: [0.5], barCount: 1, duration: 10 },
          editor: {
            deletedSegmentIds: [],
            extraSegments: [],
            segmentEditSettings: [],
            segments: [segment],
            subtitleSets: { voice: [{ id: 1, start: 1, end: 3, text: '예전 자막' }], scenario: [], active: 'voice' },
            subtitleStyle: DEFAULT_SUBTITLE_STYLE,
            thumbnails: {},
          },
        },
        meta: { request_id: 'req_test' },
      }),
    ),
  );
  await page.route('**/mock-video.mp4*', (route) => route.fulfill({ status: 404 }));
  await page.goto('/workspace/p1');
  await page.getByRole('tab', { name: /^자막/ }).click();
}

async function startVoiceSubtitles(page: Page) {
  await page.getByRole('button', { name: '자동 자막 생성하기' }).click();
  await page.getByRole('button', { name: '음성대로 만들기' }).click();
  await page.getByRole('button', { name: '만들기', exact: true }).click();
}

for (const outcome of ['success', 'error'] as const) {
  test(`regenerating voice subtitles clears the old ones right away (${outcome})`, async ({ page }) => {
    let finish = false;
    await openEditorWithSubtitle(page);
    await page.route('**/transcribe/jobs', (route) => route.fulfill(json({ status: 'queued', job_id: 't1' })));
    await page.route('**/transcribe/jobs/t1', (route) => {
      if (!finish) return route.fulfill(json({ status: 'running', progress: 10, message: '', segments: [] }));
      return route.fulfill(
        json(outcome === 'success' ? { status: 'success', progress: 100, message: '', segments: [{ id: 1, start: 2, end: 4, text: '새 자막' }] } : { status: 'error', progress: 10, message: '', segments: [], error: '인식 실패' }),
      );
    });

    const values = () => page.locator('textarea, input').evaluateAll((nodes) => nodes.map((node) => (node as HTMLInputElement).value));
    await expect.poll(values).toContain('예전 자막');

    await startVoiceSubtitles(page);
    await expect(page.getByRole('button', { name: /음성 인식 중/ })).toBeVisible();
    await expect.poll(values).not.toContain('예전 자막');

    finish = true;
    await expect.poll(values).toContain(outcome === 'success' ? '새 자막' : '예전 자막');
    if (outcome === 'success') expect(await values()).not.toContain('예전 자막');
  });
}
