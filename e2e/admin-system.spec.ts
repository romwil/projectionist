/**
 * System is six sub-pages. Each opens with a status strip and hides Coming soon.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin System", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
  });

  test("each System sub-page opens, has a status strip, and has no Coming soon", async ({ page }) => {
    await page.goto("/admin/system/connections");
    await expect(page.getByTestId("system-connections-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/system/health");
    await expect(page.getByTestId("system-health-status")).toBeVisible();
    await expect(page.getByTestId("health-backups")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/system/tasks");
    await expect(page.getByTestId("system-tasks-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/system/logs");
    await expect(page.getByTestId("system-logs-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/system/network");
    await expect(page.getByTestId("system-network-status")).toBeVisible();
    await expect(page.getByTestId("lobby-port")).toBeVisible();
    await expect(page.getByTestId("lan-cidrs")).toBeVisible();
    await expect(page.getByTestId("allow-public-addresses")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/system/advanced");
    await expect(page.getByTestId("system-advanced-status")).toBeVisible();
    await expect(page.getByTestId("movie-library-path")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("owner changes one real setting on System pages that have one", async ({ page }) => {
    await page.goto("/admin/system/connections");
    await page.getByTestId("connection-open-llm").click();
    const model = page.getByTestId("llm-model-input-llm-model-options-connections");
    await model.fill("model-from-system-check");
    await expect(model).toHaveValue("model-from-system-check");

    await page.goto("/admin/system/advanced");
    const movies = page.getByTestId("movie-library-path");
    await movies.fill("/movies");
    await expect(movies).toHaveValue("/movies");

    await page.goto("/admin/system/network");
    await page.getByTestId("away-address").fill("https://away.example.test");
    await expect(page.getByTestId("away-address")).toHaveValue("https://away.example.test");

    await page.goto("/admin/system/health");
    const keep = page.getByTestId("admin-backup-offsite-keep");
    await expect(keep).toBeVisible();
    await keep.fill("7");
    await expect(keep).toHaveValue("7");
  });
});
