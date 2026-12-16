import { expect, test, type Page } from '@playwright/test';
import { createProject, mockAuthApi } from './support/flows';

async function openProjectsWithOne(page: Page) {
  await createProject(page);
  await mockAuthApi(page);
  // 업로드 화면에서는 아직 프로젝트가 만들어지지 않으므로 목록 mock에 하나를 넣는다.
  await page.evaluate(() => fetch('/api/v1/projects', { method: 'POST', body: JSON.stringify({ title: '지울 프로젝트', format: '9:16' }) }));
  await page.goto('/workspace');
  await expect(page.getByText('지울 프로젝트')).toBeVisible();
}

async function confirmDelete(page: Page) {
  await page.locator('div.justify-self-end > button').first().click();
  await page.getByRole('button', { name: '삭제', exact: true }).click();
  await expect(page.getByText('모두 영구적으로 삭제됩니다')).toBeVisible();
  await page.getByRole('button', { name: '삭제', exact: true }).last().click();
}

test('삭제하면 영구 삭제로 알리고 되돌리기 버튼은 없다', async ({ page }) => {
  await openProjectsWithOne(page);
  const deleted = page.waitForRequest((request) => request.method() === 'DELETE');
  await confirmDelete(page);
  await deleted;
  await expect(page.getByText('"지울 프로젝트" 영구 삭제됨')).toBeVisible();
  await expect(page.getByRole('button', { name: '실행 취소' })).toHaveCount(0);
  await expect(page.getByText('지울 프로젝트', { exact: true })).toHaveCount(0);
});

test('삭제에 실패하면 프로젝트를 목록에 되돌려 놓는다', async ({ page }) => {
  await openProjectsWithOne(page);
  await page.route('**/api/v1/projects/*?version=*', (route) => route.fulfill({ status: 500, contentType: 'application/json', body: JSON.stringify({ error: { message: 'x' } }) }));
  await confirmDelete(page);
  await expect(page.getByText('삭제에 실패했어요')).toBeVisible();
  await expect(page.getByText('지울 프로젝트', { exact: true })).toBeVisible();
});
