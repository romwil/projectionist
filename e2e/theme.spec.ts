import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Theme chrome", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("theme toggle sets data-theme on document", async ({ page }) => {
    await page.addInitScript(() => {
      localStorage.setItem("projectionist.ui_theme", "lights_up");
    });
    await page.route("**/api/auth/me", async (route) => {
      if (route.request().method() === "PATCH") {
        const body = route.request().postDataJSON() as { ui_theme?: string };
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            authenticated: true,
            user: {
              id: "bootstrap-owner",
              display_name: "Owner",
              role: "owner",
              ui_theme: body.ui_theme || "lights_up",
              ui_font_size: "medium",
            },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          user: {
            id: "bootstrap-owner",
            display_name: "Owner",
            role: "owner",
            ui_theme: "lights_up",
            ui_font_size: "medium",
          },
        }),
      });
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "lights-up");

    // Account menu lights switch: Down → Up
    await page.getByTestId("account-menu-button").click();
    await page.getByTestId("account-menu-theme-down").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "lights-down");

    await page.getByTestId("account-menu-theme-up").click();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "lights-up");
  });

  test("profile menu stays clickable above workspace", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, {
      id: "user-1",
      display_name: "Test User",
      role: "owner",
      ui_theme: "lights_down",
      ui_font_size: "medium",
    });
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();

    const trigger = page.getByTestId("account-menu-button");
    await expect(trigger).toBeVisible();
    await trigger.click();
    await expect(page.getByTestId("account-menu")).toBeVisible();
    await expect(page.getByTestId("account-menu-signout")).toBeVisible();
  });

  test("explore tab navigates to explore shell", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    const explore = page.getByTestId("topbar-explore-link");
    await expect(explore).toBeVisible();
    await explore.click();
    await expect(page.getByTestId("explore-page")).toBeVisible();
    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    await expect(page.getByTestId("ex-section-new")).toBeVisible();
    await expect(page.getByTestId("ex-header").getByRole("link", { name: "Related titles" })).toBeVisible();
  });
});
