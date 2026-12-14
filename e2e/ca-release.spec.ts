import { expect, test } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLibrarySyncJobs,
  resetMockCertifications,
  runningLibrarySyncJob,
} from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("CA release mocked flows", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("health endpoint responds and app shell loads", async ({ page, request }) => {
    const health = await request.get("/api/health");
    expect(health.ok()).toBeTruthy();
    const body = await health.json();
    expect(body).toMatchObject({ status: "ok" });

    // EXP-013: Explore is home regardless of LLM.
    await mockFeatures(page, { llm_configured: true });
    await page.goto("/");
    await expect(page).toHaveURL(/\/explore$/);
    await expect(page.getByTestId("explore-page")).toBeVisible();
  });

  test("without a chat provider Explore still explains the missing model", async ({ page }) => {
    await mockFeatures(page, { llm_configured: false });
    await page.goto("/");
    await expect(page).toHaveURL(/\/explore$/);
    await expect(page.getByTestId("ex-owner-llm-notice")).toContainText(
      "Connect a language model in Admin",
    );
  });

  test("the bell's Activity shows a running library sync", async ({ page }) => {
    // design/specs/system.md §1: running work moved from StatusDock into the bell panel.
    await mockLibrarySyncJobs(page, [runningLibrarySyncJob()]);
    await page.goto("/chat");
    await page.getByTestId("topbar-inbox-button").click();
    await page.getByTestId("bell-tab-activity").click();
    await expect(
      page.getByTestId("bell-job-running").filter({ hasText: /Scanning Plex movies/i }),
    ).toBeVisible();
  });

  test("config library sync card shows friendly phase label and percent", async ({
    page,
    request,
  }) => {
    await completeOnboardingViaApi(request);
    await mockLibrarySyncJobs(page, [runningLibrarySyncJob()]);

    await page.goto("/admin/sync");
    await page.getByTestId("library-sync-card").waitFor();

    const status = page.getByTestId("library-sync-job-status");
    await expect(status).toBeVisible();
    await expect(status).toContainText("Scanning movies");
    await expect(status).toContainText("18%");
    await expect(status).toContainText("Scanning Plex movies");

    await expect(page.locator("body")).not.toContainText("(Phase 8)");
    await expect(page.locator("body")).not.toContainText("Phase 8");
  });

  test("config maintenance has no phase labels in copy", async ({ page, request }) => {
    await completeOnboardingViaApi(request);
    await page.goto("/admin/overview");
    await page.getByTestId("household-health-hero").waitFor();
    await page.goto("/admin/sync");
    await expect(page.getByTestId("library-sync-card")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("(Phase");
  });
});
