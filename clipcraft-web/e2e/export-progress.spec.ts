import { expect, test } from '@playwright/test';
import { mockAuthApi } from './support/flows';

const json = (body: unknown) => ({ body: JSON.stringify(body), contentType: 'application/json', status: 200 });

test('export shows 100% only after the whole video has been downloaded', async ({ page }) => {
  await mockAuthApi(page);
  await page.route('**/api/v1/projects/p1/**', (route) =>
    route.fulfill(
      json({
        data: {
          project: { id: 'p1', title: 'QA', preview_url: null },
          job_id: 'analysis-job',
          video: { url: '/mock-video.mp4', path: '/tmp/mock-source.mp4', name: 'source.mp4' },
          analysis: { segments: [{ id: 1, start: 0, end: 5, title: '장면', scenario: '장면', score: 0.9 }], amplitudes: [0.5], barCount: 1, duration: 10 },
          editor: null,
        },
        meta: { request_id: 'req_test' },
      }),
    ),
  );
  await page.route('**/mock-video.mp4*', (route) => route.fulfill({ status: 404 }));
  await page.route('**/export/jobs', (route) => route.fulfill(json({ status: 'queued', job_id: 'job1' })));
  await page.route('**/export/jobs/job1', (route) => route.fulfill(json({ status: 'success', progress: 100 })));

  // 내려받기를 절반씩 나눠 보내고, 테스트가 허락할 때만 다음 조각을 보낸다.
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window);
    const gates: Array<() => void> = [];
    Object.assign(window, { sendNextChunk: () => gates.shift()?.() });
    window.fetch = (input, init) => {
      if (!String(input).endsWith('/export/jobs/job1/download')) return originalFetch(input, init);
      const nextChunk = () => new Promise<void>((resolve) => gates.push(resolve));
      const body = new ReadableStream<Uint8Array>({
        async start(controller) {
          await nextChunk();
          controller.enqueue(new Uint8Array(500));
          await nextChunk();
          controller.enqueue(new Uint8Array(500));
          controller.close();
        },
      });
      return Promise.resolve(new Response(body, { headers: { 'content-length': '1000', 'content-type': 'video/mp4' } }));
    };
  });
  const sendNextChunk = () => page.evaluate(() => (window as unknown as { sendNextChunk: () => void }).sendNextChunk());

  await page.goto('/workspace/p1');
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'MP4로 내보내기' }).click();

  // 서버 작업은 끝났지만 아직 한 바이트도 못 받음
  await expect(page.getByRole('button', { name: '내보내는 중… 90%' })).toBeVisible();
  await sendNextChunk();
  await expect(page.getByRole('button', { name: '내보내는 중… 94%' })).toBeVisible();
  await sendNextChunk();

  await download;
  await expect(page.getByText('내보내기가 완료됐어요')).toBeVisible();
});
