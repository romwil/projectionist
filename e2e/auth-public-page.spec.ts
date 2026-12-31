import { expect, test } from "@playwright/test";
import {
  mockAuthUnauthenticated,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const LEAKS = [
  /household.?name/i,
  /\b\d+\s+(films|movies|shows|titles)\b/i,
  /poster/i,
];

test.describe("Public sign-in page", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUnauthenticated(page);
  });

  test("shows the brand line and no library data", async ({ page }) => {
    await page.goto("/login");
    const login = page.getByTestId("login-page");
    await expect(login).toBeVisible();
    await expect(page.getByTestId("auth-signin-home")).toHaveText("Lights down. You're home.");
    await expect(login.locator("img")).toHaveCount(0);
    await expect(login.locator("[data-testid*='poster']")).toHaveCount(0);
    const text = await login.innerText();
    expect(text).not.toMatch(/household'?s own collection/i);
    for (const leak of LEAKS) {
      expect(text).not.toMatch(leak);
    }
  });
});
