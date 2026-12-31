/**
 * Library is six sub-pages. Each opens with a status strip and hides Coming soon.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Library", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true, seerr_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
  });

  test("each Library sub-page opens, has a status strip, and has no Coming soon", async ({ page }) => {
    await page.goto("/admin/library/plex");
    await expect(page.getByTestId("library-plex-status")).toBeVisible();
    await expect(page.getByTestId("plex-library-mapping")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/library/arrivals");
    await expect(page.getByTestId("library-arrivals-status")).toBeVisible();
    await expect(page.getByTestId("arrivals-card")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/library/fix-ups");
    await expect(page.getByTestId("library-fix-ups-status")).toBeVisible();
    await expect(page.getByTestId("libraries-panel-identify")).toBeVisible();
    await expect(page.getByTestId("libraries-panel-rematch")).toBeVisible();
    await expect(page.getByTestId("libraries-panel-repair")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/library/requests");
    await expect(page.getByTestId("library-requests-status")).toBeVisible();
    await expect(page.getByTestId("radarr-register-existing-card")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/library/knowledge");
    await expect(page.getByTestId("library-knowledge-status")).toBeVisible();
    await expect(page.getByTestId("plex-collections-enabled")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/library/cleanup");
    await expect(page.getByTestId("library-cleanup-status")).toBeVisible();
    await expect(page.getByTestId("ask-delete-confirmation-toggle")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("owner changes one real setting on each Library page that has one", async ({ page }) => {
    await page.goto("/admin/library/plex");
    const hour = page.getByTestId("library-sync-hour");
    await hour.selectOption("3");
    await expect(hour).toHaveValue("3");

    await page.goto("/admin/library/arrivals");
    const poll = page.getByTestId("arrivals-poll-interval");
    await poll.selectOption("30");
    await expect(poll).toHaveValue("30");

    await page.goto("/admin/library/knowledge");
    await page.getByTestId("plex-collections-enabled").locator("input").click();

    await page.goto("/admin/library/cleanup");
    const ask = page.getByTestId("ask-delete-confirmation-toggle");
    await expect(ask).toBeVisible();
    await ask.click();

    await page.goto("/admin/library/requests");
    await expect(page.getByTestId("seerr-url")).toBeVisible();
    await page.getByTestId("seerr-url").fill("http://seerr.example.test");
    await expect(page.getByTestId("seerr-url")).toHaveValue("http://seerr.example.test");
  });
});
