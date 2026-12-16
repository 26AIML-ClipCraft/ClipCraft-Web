import { expect, test, type Page } from '@playwright/test';
import { mockAuthApi, runAnalysisFlow } from './support/flows';

/** 새로고침 뒤에도 같은 편집 화면이 열리도록 프로젝트 편집 상태를 메모리에 둔다. */
async function mockStateApi(page: Page) {
  const saved: Record<string, unknown> = {};
  await page.route('**/api/v1/projects/*/state', async (route) => {
    const request = route.request();
    if (request.method() === 'PUT') {
      Object.assign(saved, request.postDataJSON());
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: {} }) });
    }
    const data = { project: { id: 'p1', title: 't', preview_url: 'x' }, analysis: saved.analysis ?? null, editor: saved.editor ?? null, job_id: saved.job_id ?? null, video: { name: 'sample.mp4', url: '/e2e-video.mp4', path: '/tmp/mock-source.mp4' } };
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data }) });
  });
}

async function openAssistant(page: Page) {
  await mockAuthApi(page); // 아래 상태 mock이 이보다 먼저 적용되도록 공통 mock을 먼저 건다.
  await mockStateApi(page);
  await runAnalysisFlow(page);
  await expect(page).toHaveURL(/\/editor\/mock-job$/);
  const requests: { project_id?: string; thread_id: string }[] = [];
  await page.route('**/chat/edit', (route) => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ reply: `답변 ${requests.length}`, commands: [], needs_confirm: false, question: null }) });
  });
  await page.getByTestId('assistant-toggle').click();
  return requests;
}

async function send(page: Page, text: string, replies: number) {
  await page.getByTestId('chat-input').fill(text);
  await page.getByTestId('chat-send-button').click();
  await expect(page.getByTestId('chat-message')).toHaveCount(replies);
}

test('AI 어시스턴트 대화는 프로젝트에 저장되고, 다시 열면 이어서 보인다', async ({ page }) => {
  const requests = await openAssistant(page);
  const saved = page.waitForResponse((response) => response.url().endsWith('/projects/p1/chat/messages'));
  await send(page, '첫 번째 요청', 2);
  await expect(page.getByTestId('chat-message').last()).toContainText('답변 1');
  await saved;

  await page.reload();
  await page.getByTestId('assistant-toggle').click();

  const messages = page.getByTestId('chat-message');
  await expect(messages).toHaveCount(2);
  await expect(messages.first()).toContainText('첫 번째 요청');
  await expect(messages.last()).toContainText('답변 1');

  await send(page, '두 번째 요청', 4);
  await expect(messages.nth(2)).toContainText('두 번째 요청');
  // AI가 이어받을 수 있게 프로젝트를 알리고, 다시 열면 새 대화 id를 쓴다.
  expect(requests.map((request) => request.project_id)).toEqual(['p1', 'p1']);
  expect(requests[1].thread_id).not.toBe(requests[0].thread_id);
});

test('기록 초기화를 하면 다시 열어도 비어 있다', async ({ page }) => {
  await openAssistant(page);
  await send(page, '지울 요청', 2);
  let deletes = 0;
  page.on('request', (request) => {
    if (request.method() === 'DELETE' && request.url().endsWith('/projects/p1/chat')) deletes += 1;
  });
  const modal = page.getByTestId('chat-reset-modal');

  // 취소, Esc, 바깥 누르기, 그리고 처음 초점에서 Enter·스페이스는 아무것도 지우지 않는다.
  const closers = [
    () => page.getByTestId('chat-reset-cancel').click(),
    () => page.keyboard.press('Escape'),
    () => page.mouse.click(10, 10),
    () => page.keyboard.press('Enter'),
    () => page.keyboard.press('Space'),
  ];
  for (const close of closers) {
    await page.getByTestId('chat-reset').click();
    await expect(page.getByTestId('chat-reset-cancel')).toBeFocused();
    await close();
    await expect(modal).toHaveCount(0);
  }
  await expect(page.getByTestId('chat-message')).toHaveCount(2);
  expect(deletes).toBe(0);
  expect(await page.locator('video').evaluate((video: HTMLVideoElement) => video.paused)).toBe(true);

  await page.getByTestId('chat-reset').click();
  await page.getByTestId('chat-reset-confirm').click();
  await expect(page.getByTestId('chat-message')).toHaveCount(0);
  expect(deletes).toBe(1);

  await page.reload();
  await page.getByTestId('assistant-toggle').click();
  await expect(page.getByText('어떤 장면을 편집할까요?')).toBeVisible();
  await expect(page.getByTestId('chat-message')).toHaveCount(0);
});

test('저장에 실패하면 알리고, 지우기에 실패하면 대화를 남긴다', async ({ page }) => {
  await openAssistant(page);
  await page.route('**/api/v1/projects/p1/chat**', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ error: { message: 'x' } }) }));

  await send(page, '저장 안 되는 요청', 2);
  await expect(page.getByTestId('chat-history-error')).toHaveText('이번 대화를 저장하지 못했어요.');

  await page.getByTestId('chat-reset').click();
  await page.getByTestId('chat-reset-confirm').click();
  await expect(page.getByTestId('chat-history-error')).toContainText('지우지 못했어요');
  await expect(page.getByTestId('chat-message')).toHaveCount(2);
});

test('저장된 대화가 길면 창을 열 때 마지막 대화가 보이고, 불러오지 못해도 대화는 할 수 있다', async ({ page }) => {
  await openAssistant(page);
  const old = Array.from({ length: 30 }, (_, index) => ({ role: index % 2 ? 'system' : 'user', content: `예전 대화 ${index + 1}`, createdAt: '2026-01-05T01:00:00.000Z' }));
  let fail = false;
  await page.route('**/api/v1/projects/p1/chat', (route) =>
    fail
      ? route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ error: { message: 'x' } }) })
      : route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: { messages: old } }) }),
  );

  await page.reload();
  await page.getByTestId('assistant-toggle').click();
  await expect(page.getByTestId('chat-message')).toHaveCount(30);
  await expect(page.getByText('예전 대화 30', { exact: true })).toBeInViewport();
  await expect(page.getByTestId('chat-message').last()).toContainText('1월 5일');

  fail = true;
  await page.reload();
  await page.getByTestId('assistant-toggle').click();
  await expect(page.getByTestId('chat-history-error')).toHaveText('이전 대화를 불러오지 못했어요.');
  await send(page, '새 요청', 2);
});
