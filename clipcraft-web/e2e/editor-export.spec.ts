import { expect, test } from '@playwright/test';
import { openEditorWithVideoPath } from './support/flows';

const json = (body: unknown, status = 200) => ({ body: JSON.stringify(body), contentType: 'application/json', status });

test('export shows the server error when the job fails', async ({ page }) => {
  await openEditorWithVideoPath(page);

  await page.route('**/export/jobs', (route) => route.fulfill(json({ status: 'queued', job_id: 'job2' })));
  await page.route('**/export/jobs/job2', (route) => route.fulfill(json({ status: 'error', progress: 20, error: '자막 폰트 폴더를 찾을 수 없습니다.' })));

  await page.getByRole('button', { name: 'MP4로 내보내기' }).click();

  await expect(page.getByText('내보내기에 실패했어요: 자막 폰트 폴더를 찾을 수 없습니다.')).toBeVisible();
  await expect(page.getByRole('button', { name: 'MP4로 내보내기' })).toBeEnabled();
});

test('export reports a restarted server (job not found)', async ({ page }) => {
  await openEditorWithVideoPath(page);

  await page.route('**/export/jobs', (route) => route.fulfill(json({ status: 'queued', job_id: 'job3' })));
  await page.route('**/export/jobs/job3', (route) => route.fulfill(json({ detail: 'Export job not found' }, 404)));

  await page.getByRole('button', { name: 'MP4로 내보내기' }).click();

  await expect(page.getByText(/서버가 다시 시작돼서 내보내기가 중단됐어요/)).toBeVisible();
});
