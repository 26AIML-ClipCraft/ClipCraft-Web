import { expect, test, type Page, type Route } from '@playwright/test';
import { statSync } from 'node:fs';
import { addScenarios, createProject, mockAnalysisApi, projectName, sampleVideoPath, scenarios, uploadSampleVideo } from './support/flows';

const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

/** 분석을 끝내고 편집 화면에 들어간다. 편집 화면의 "시나리오 추가"는 서버에 있는 분석 영상(video_path)이 필요하다. */
async function openEditor(page: Page) {
  await mockAnalysisApi(page);
  await page.route('**/analyze/jobs/mock-job', (route) =>
    json(route, {
      status: 'success',
      progress: 100,
      step_id: 5,
      step_label: '하이라이트 구간 확정',
      message: 'mock analysis complete',
      logs: [],
      project: projectName,
      video_path: '/tmp/tmpmock.mp4',
      error: null,
      results: scenarios.map((scenario, index) => ({
        project_name: projectName,
        id: index + 1,
        scenario,
        title: scenario,
        start: 12 + index * 20,
        end: 20 + index * 20,
        audio: { duration: 90, barCount: 88, amplitudes: Array.from({ length: 88 }, () => 0.5) },
      })),
    }),
  );
  await createProject(page);
  // 영상은 조각 업로드(/api/v1/uploads)로 올린다. createProject가 등록한 /api/v1 mock보다 뒤에 등록해야 먼저 적용된다.
  await page.route('**/api/v1/uploads**', (route) =>
    json(route, { data: route.request().method() === 'POST' ? { upload_id: 'mock-upload', chunk_size: 100_000_000 } : { received: statSync(sampleVideoPath).size } }),
  );
  await uploadSampleVideo(page);
  await addScenarios(page);
  await page.getByTestId('analyze-start-button').click();
  await expect(page.getByTestId('result-card')).toHaveCount(3);
  // 화면을 연 직후 0.8초 안의 변경은 편집 기록에 넣지 않는다(저장값 동기화와 구분하려는 것). 실제 사용에서는 그 뒤에 추가한다.
  await page.waitForTimeout(1000);
}

test.describe('편집 화면 시나리오 추가', () => {
  test('찾은 구간을 목록 끝에 추가하고, 되돌리기로 뺄 수 있다', async ({ page }) => {
    await openEditor(page);
    let requested: { video_path: string; scenarios: string[] } | null = null;
    await page.route('**/analyze/scenarios', (route) => {
      requested = route.request().postDataJSON();
      return json(route, { results: [{ scenario: '새로 찾은 장면', start: 61.2, end: 70 }] });
    });

    await page.getByTestId('editor-scenario-input').fill('새로 찾은 장면');
    await page.getByTestId('editor-scenario-add-button').click();

    await expect(page.getByTestId('result-card')).toHaveCount(4);
    await expect(page.getByTestId('result-card').last()).toContainText('새로 찾은 장면');
    await expect(page.getByTestId('result-card').last()).toHaveAttribute('data-active', 'true');
    await expect(page.getByTestId('result-start-time').last()).toHaveText('01:01');
    await expect(page.getByTestId('editor-scenario-input')).toHaveValue('');
    expect(requested).toEqual({ video_path: '/tmp/tmpmock.mp4', scenarios: ['새로 찾은 장면'] });

    await page.getByTestId('undo-button').click();
    await expect(page.getByTestId('result-card')).toHaveCount(3);
    await page.getByTestId('redo-button').click();
    await expect(page.getByTestId('result-card')).toHaveCount(4);
  });

  test('영상에서 찾지 못하면 안내를 보여 주고 목록은 그대로다', async ({ page }) => {
    await openEditor(page);
    await page.route('**/analyze/scenarios', (route) => json(route, { results: [null] }));

    await page.getByTestId('editor-scenario-input').fill('없는 장면');
    await page.getByTestId('editor-scenario-add-button').click();

    await expect(page.getByTestId('editor-scenario-error')).toContainText('없는 장면');
    await expect(page.getByTestId('result-card')).toHaveCount(3);
    await expect(page.getByTestId('editor-scenario-input')).toHaveValue('없는 장면'); // 고쳐서 다시 시도할 수 있게 남긴다
  });

  test('이미 있는 구간이면 중복으로 넣지 않는다', async ({ page }) => {
    await openEditor(page);
    await page.route('**/analyze/scenarios', (route) => json(route, { results: [{ scenario: '같은 구간', start: 12, end: 20 }] }));

    await page.getByTestId('editor-scenario-input').fill('같은 구간');
    await page.getByTestId('editor-scenario-add-button').click();

    await expect(page.getByTestId('editor-scenario-error')).toContainText('이미 목록에 있는 구간');
    await expect(page.getByTestId('result-card')).toHaveCount(3);
  });

  test('서버 오류 문구를 그대로 보여 준다', async ({ page }) => {
    await openEditor(page);
    await page.route('**/analyze/scenarios', (route) => route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: '분석 서버(ReVision)가 아직 준비되지 않았습니다. 잠시 후 다시 시도해 주세요.' }) }));

    await page.getByTestId('editor-scenario-input').fill('아무 장면');
    await page.getByTestId('editor-scenario-add-button').click();

    await expect(page.getByTestId('editor-scenario-error')).toContainText('ReVision');
    await expect(page.getByTestId('result-card')).toHaveCount(3);
  });

  test('일반 사용자에게는 시연용 버튼이 보이지 않는다', async ({ page }) => {
    await page.route('**/analyze/scenarios/demo', (route) => json(route, { enabled: false }));
    await openEditor(page);

    await expect(page.getByTestId('editor-scenario-add-button')).toBeVisible();
    await expect(page.getByTestId('editor-scenario-add-nocache-button')).toHaveCount(0);
    await expect(page.getByTestId('editor-scenario-timings')).toHaveCount(0);
  });

  test('시연 계정은 캐시 없이 찾기와 캐시 사용의 소요 시간을 비교한다', async ({ page }) => {
    await page.route('**/analyze/scenarios/demo', (route) => json(route, { enabled: true }));
    await openEditor(page);
    const requests: Array<Record<string, unknown>> = [];
    await page.route('**/analyze/scenarios', (route) => {
      const body = route.request().postDataJSON();
      requests.push(body);
      return json(route, {
        results: [{ scenario: '비교 장면', start: 61.2, end: 70 }],
        timing: body.no_cache
          ? { features_sec: 14.2, ground_sec: 3.1, features_source: 'encoded', query_cache_hits: 0 }
          : { features_sec: 0.1, ground_sec: 3, features_source: 'db_cache', query_cache_hits: 0 },
      });
    });

    await page.getByTestId('editor-scenario-input').fill('비교 장면');
    await page.getByTestId('editor-scenario-add-nocache-button').click();
    await expect(page.getByTestId('editor-scenario-timing-noCache')).toContainText('영상 특징 14.2초 (새로 인코딩)');
    await expect(page.getByTestId('result-card')).toHaveCount(4);
    await expect(page.getByTestId('editor-scenario-input')).toHaveValue('비교 장면'); // 다른 버튼도 바로 누를 수 있게 남긴다

    // 같은 구간이라 목록에는 더하지 않지만 시간은 기록한다.
    await page.getByTestId('editor-scenario-add-button').click();
    await expect(page.getByTestId('editor-scenario-timing-cached')).toContainText('영상 특징 0.1초 (캐시)');
    await expect(page.getByTestId('editor-scenario-error')).toContainText('이미 목록에 있는 구간');
    await expect(page.getByTestId('result-card')).toHaveCount(4);

    expect(requests).toEqual([
      { video_path: '/tmp/tmpmock.mp4', scenarios: ['비교 장면'], no_cache: true },
      { video_path: '/tmp/tmpmock.mp4', scenarios: ['비교 장면'] },
    ]);
    await page.getByTestId('editor-scenario-add').screenshot({ path: 'test-results/scenario-demo.png' });
  });
});
