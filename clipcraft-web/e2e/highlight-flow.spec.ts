import { expect, test, type Page, type Route } from '@playwright/test';
import { createProject, mockAnalysisApi, uploadSampleVideo } from './support/flows';

const HIGHLIGHTS = [
  { id: 1, start: 8, end: 20, label: '양념 재료 그릇에 넣기' },
  { id: 2, start: 22, end: 34, label: '손으로 양념 비비기' },
  { id: 3, start: 126, end: 138, label: '젓가락으로 양념 버무리기' },
];
const DURATION = 298;

function json(route: Route, body: unknown) {
  return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
}

async function mockHighlightApi(page: Page, options: { running?: boolean } = {}) {
  const counter = { starts: 0 };
  await page.route('**/highlights/jobs', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    counter.starts += 1;
    return json(route, { status: 'queued', job_id: `mock-hl-${counter.starts}` });
  });
  await page.route('**/highlights/jobs/mock-hl-*', async (route) => {
    if (options.running) {
      return json(route, { status: 'running', progress: 42, step_id: 3, step_label: '오디오 파형 분석', message: '음량 변화 추출 중', logs: ['✓  영상 파일 수신'], project: 'p', found: [HIGHLIGHTS[0]] });
    }
    return json(route, {
      status: 'success',
      progress: 100,
      step_id: 5,
      step_label: '후보 구간 확정',
      message: '완료',
      logs: ['✓  후보 구간 확정'],
      project: 'p',
      video_path: '/tmp/mock.mp4',
      result: {
        duration: DURATION,
        highlights: HIGHLIGHTS,
        audio: { barCount: 88, amplitudes: Array.from({ length: 88 }, (_, i) => Number((0.1 + Math.abs(Math.sin(i * 0.4)) * 0.8).toFixed(3))) },
      },
    });
  });
  return counter;
}

test.describe('찾는 방법 패널', () => {
  test.beforeEach(async ({ page }) => {
    await mockAnalysisApi(page);
    await createProject(page);
  });

  test('다시 추출은 같은 영상으로 새 작업을 시작한다', async ({ page }) => {
    const highlights = await mockHighlightApi(page);
    await uploadSampleVideo(page);
    await page.getByTestId('method-tab-highlight').click();
    await page.getByTestId('analyze-start-button').click();
    await expect(page.getByTestId('highlight-title')).toBeVisible();

    await page.getByTestId('highlight-retry').click();
    await expect.poll(() => highlights.starts).toBe(2);
    await expect(page.getByTestId('highlight-title')).toBeVisible();
  });

  test('분석을 취소하고 돌아오면 영상·방법·입력한 장면이 그대로 남는다', async ({ page }) => {
    await mockHighlightApi(page, { running: true });
    await uploadSampleVideo(page);
    await page.getByTestId('scenario-input').fill('남아 있어야 하는 장면');
    await page.getByTestId('add-scenario-button').click();
    await page.getByTestId('method-tab-highlight').click();
    await page.getByTestId('analyze-start-button').click();

    await expect(page.getByTestId('scan-strip')).toBeVisible();
    await expect(page.getByText('찾은 하이라이트')).toBeVisible();
    await page.getByTestId('analysis-cancel').click();

    await expect(page).toHaveURL(/\/upload$/);
    await expect(page.getByText('sample.mp4')).toBeVisible();
    await expect(page.getByTestId('method-tab-highlight')).toHaveAttribute('aria-selected', 'true');
    await page.getByTestId('method-tab-manual').click();
    await expect(page.getByTestId('scenario-item-input')).toHaveValue('남아 있어야 하는 장면');
    await expect(page.getByTestId('project-title-input')).toHaveValue('김치찌개 브이로그 쇼츠');
  });
});
