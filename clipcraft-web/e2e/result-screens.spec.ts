import { expect, test, type Page, type Route } from '@playwright/test';
import { createProject, mockAnalysisApi, uploadSampleVideo } from './support/flows';

const SCENES = ['양념 재료를 그릇에 넣는 장면', '손으로 양념을 비비는 장면', '젓가락으로 양념을 버무리는 장면'];
const TIMES = [[8, 20], [22, 34], [126, 138]];
const audio = { barCount: 88, amplitudes: Array.from({ length: 88 }, (_, i) => 0.1 + Math.abs(Math.sin(i * 0.4)) * 0.8) };
const json = (route: Route, body: unknown) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });

async function mockHighlights(page: Page) {
  await page.route('**/highlights/jobs', (route) => json(route, { status: 'queued', job_id: 'hl1' }));
  await page.route('**/highlights/jobs/hl1', (route) =>
    json(route, { status: 'success', progress: 100, step_id: 5, step_label: '완료', message: '완료', logs: [], project: 'p', video_path: '/tmp/m.mp4', result: { duration: 298, audio, highlights: SCENES.map((label, i) => ({ id: i + 1, label, start: TIMES[i][0], end: TIMES[i][1] })) } }),
  );
}

async function mockScenario(page: Page) {
  await page.route('**/scenario/jobs', (route) => json(route, { status: 'queued', job_id: 'sc1' }));
  await page.route('**/scenario/jobs/sc1', (route) =>
    json(route, { status: 'success', progress: 100, message: '완료', video_path: '/tmp/m.mp4', result: { title: '양념 만들기', summary: '재료를 넣고 버무리는 흐름이에요.', duration: 298, audio, scenes: SCENES.map((description, i) => ({ order: i + 1, description, reason: `이유 ${i + 1}`, start: TIMES[i][0], end: TIMES[i][1] })) } }),
  );
}

const flows = [
  { name: '하이라이트 추출', method: 'highlight', mock: mockHighlights, url: /\/highlights$/, title: '하이라이트 3곳을 찾았어요', list: '하이라이트 구간 · 3', editor: /\/editor\/hl1$/, ids: { title: 'highlight-title', row: 'highlight-row', check: 'highlight-check', summary: 'highlight-summary', confirm: 'highlight-start-editing', retry: 'highlight-retry' } },
  { name: '시나리오 추천', method: 'recommend', mock: mockScenario, url: /\/ai-scenario$/, title: '양념 만들기', list: '추천 장면 · 3', editor: /\/editor\/sc1$/, ids: { title: 'recommend-title', row: 'scenario-scene-row', check: 'scenario-check', summary: 'recommend-summary', confirm: 'recommend-add', retry: 'recommend-retry' } },
];

for (const flow of flows) {
  test(`${flow.name}: 같은 결과 화면에서 고른 구간만 시간 순서로 편집 화면에 넘어간다`, async ({ page }) => {
    await mockAnalysisApi(page);
    await createProject(page);
    await flow.mock(page);
    await uploadSampleVideo(page);
    await page.getByTestId(`method-tab-${flow.method}`).click();
    await page.getByTestId('analyze-start-button').click();

    await expect(page).toHaveURL(flow.url);
    await expect(page.getByTestId(flow.ids.title)).toHaveText(flow.title);
    await expect(page.getByText(flow.list)).toBeVisible();
    await expect(page.getByText('Full length timeline')).toBeVisible();
    const rows = page.getByTestId(flow.ids.row);
    await expect(rows).toHaveCount(3);
    await expect(rows.first()).toContainText('00:08 – 00:20 · 12초');
    if (flow.method === 'recommend') await expect(rows.first()).toContainText('이유 1');
    await expect(page.getByTestId(flow.ids.summary)).toHaveText('3개 선택 · 총 00:36');

    // 체크박스는 줄의 왼쪽에 있다
    const check = (await rows.first().getByTestId(flow.ids.check).boundingBox())!;
    const row = (await rows.first().boundingBox())!;
    expect(check.x - row.x).toBeLessThan(30);

    // 모두 빼면 편집 시작이 막히고 안내가 보인다
    for (const box of await page.getByTestId(flow.ids.check).all()) await box.click();
    await expect(page.getByTestId(flow.ids.confirm)).toBeDisabled();
    await expect(page.getByText(/편집할 (구간|장면)을 하나 이상 선택해 주세요/)).toBeVisible();
    await expect(page.getByTestId('timeline-range-2')).toHaveAttribute('data-selected', 'false');

    // 3번 → 1번 순서로 골라도 편집 화면에는 시간 순서대로 들어간다
    await page.getByTestId(flow.ids.check).nth(2).click();
    await page.getByTestId(flow.ids.check).nth(0).click();
    await expect(page.getByTestId(flow.ids.summary)).toHaveText('2개 선택 · 총 00:24');
    await page.getByTestId(flow.ids.confirm).click();

    await expect(page).toHaveURL(flow.editor);
    await expect(page.getByTestId('result-card')).toHaveCount(2);
    await expect(page.getByTestId('result-start-time').first()).toHaveText('00:08');
    await expect(page.getByTestId('result-start-time').last()).toHaveText('02:06');
  });
}
