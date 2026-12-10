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

  test("Brand v2 tokens and self-hosted fonts load in both Lights Down and Lights Up", async ({ page }) => {
    const fontResponses: Array<{ url: string; status: number }> = [];
    page.on("response", (res) => {
      if (res.url().includes("/fonts/")) {
        fontResponses.push({ url: res.url(), status: res.status() });
      }
    });

    await mockAuthUser(page, {
      id: "user-1",
      display_name: "Test User",
      role: "owner",
      ui_theme: "lights_down",
      ui_font_size: "medium",
    });
    await page.addInitScript(() => {
      localStorage.setItem("projectionist.ui_theme", "lights_down");
    });
    await page.goto("/explore");
    await expect(page.getByTestId("explore-page")).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", "lights-down");

    const downTokens = await page.evaluate(async () => {
      await document.fonts.ready;
      const root = getComputedStyle(document.documentElement);
      const body = getComputedStyle(document.body);
      const loadedFamilies = Array.from(document.fonts)
        .filter((f) => f.status === "loaded")
        .map((f) => f.family.replace(/^["']|["']$/g, ""));
      return {
        bg: root.getPropertyValue("--pj-bg").trim().toLowerCase(),
        accent: root.getPropertyValue("--pj-accent").trim().toLowerCase(),
        bodyFont: body.fontFamily,
        loadedFamilies: Array.from(new Set(loadedFamilies)),
      };
    });

    expect(downTokens.bg).toBe("#15110e");
    expect(downTokens.accent).toBe("#ff843d");
    expect(downTokens.bodyFont).toContain("Instrument Sans");
    expect(downTokens.loadedFamilies).toContain("Instrument Sans");
    expect(fontResponses.length).toBeGreaterThan(0);
    expect(fontResponses.every((r) => r.status === 200)).toBe(true);

    // Switch to Lights Up and verify tokens flip
    await page.evaluate(() => {
      document.documentElement.setAttribute("data-theme", "lights-up");
    });
    const upTokens = await page.evaluate(() => {
      const root = getComputedStyle(document.documentElement);
      return {
        bg: root.getPropertyValue("--pj-bg").trim().toLowerCase(),
        accent: root.getPropertyValue("--pj-accent").trim().toLowerCase(),
        ink: root.getPropertyValue("--pj-ink").trim().toLowerCase(),
      };
    });
    expect(upTokens.bg).toBe("#f2f2f1");
    expect(upTokens.accent).toBe("#f26a1b");
    expect(upTokens.ink).toBe("#a04209");
  });
});
