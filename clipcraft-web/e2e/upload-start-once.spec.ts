import { expect, test } from '@playwright/test';
import { addScenarios, mockAnalysisApi, mockAuthApi, projectName, uploadSampleVideo } from './support/flows';

test('프로젝트를 만드는 동안 시작 버튼을 여러 번 눌러도 한 번만 시작한다', async ({ page }) => {
  await mockAnalysisApi(page);
  await mockAuthApi(page);

  // 프로젝트 생성 응답을 늦춰, 느린 네트워크에서 다시 누르는 상황을 만든다.
  let projects = 0;
  await page.route('**/api/v1/projects', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback();
    projects += 1;
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.fallback();
  });
  let uploads = 0;
  page.on('request', (request) => {
    if (request.method() === 'POST' && new URL(request.url()).pathname.endsWith('/api/v1/uploads')) uploads += 1;
  });

  // 프로젝트 화면을 거치지 않고 들어와야 시작할 때 프로젝트를 만든다.
  await page.goto('/upload');
  await page.getByTestId('project-title-input').fill(projectName);
  await uploadSampleVideo(page);
  await addScenarios(page);

  const button = page.getByTestId('analyze-start-button');
  // 화면이 다시 그려지기 전의 연속 클릭까지 확인한다.
  await button.evaluate((element: HTMLButtonElement) => {
    element.click();
    element.click();
    element.click();
  });
  await expect(button).toBeDisabled();
  await expect(button).toContainText('시작하는 중');
  await button.click({ force: true });

  await expect(page).toHaveURL(/\/editor\/mock-job$/);
  expect(projects).toBe(1);
  expect(uploads).toBe(1);
});
