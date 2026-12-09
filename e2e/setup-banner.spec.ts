import { expect, test } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

test.describe("Setup reminder banner", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      setup_reminder: true,
    });
    await mockAuthUser(page, {
      id: "owner-1",
      display_name: "Owner",
      role: "owner",
    });
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
  });

  test("shows setup reminder banner when setup is incomplete", async ({ page }) => {
    await expect(page.getByTestId("setup-reminder-banner")).toBeVisible();
    await expect(page.getByTestId("setup-reminder-banner")).toContainText("Finish setting up");
  });

  test("banner links to setup page", async ({ page }) => {
    await page.getByTestId("setup-reminder-continue").click();
    await expect(page).toHaveURL(/\/setup/);
  });
});
