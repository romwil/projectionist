import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUnauthenticated,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

async function setTheme(page: Page, stored: "lights_down" | "lights_up") {
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("projectionist.ui_theme", value);
    } catch {
      // storage blocked
    }
  }, stored);
}

test.describe("Brand v2 Auth: host status strip & expired device code (Brief 29)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockAuthUnauthenticated(page);
  });

  test("renders Specimen A mono host status strip with live reachability, latency, and version", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setTheme(page, "lights_down");
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });
    await page.route("**/api/health", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "ok", version: "1.50.1" }),
      });
    });

    await page.goto("/login");
    const strip = page.getByTestId("auth-host-strip");
    await expect(strip).toBeVisible();
    await expect(strip).toHaveAttribute("data-status", "reachable");
    await expect(strip).toContainText("reachable");
    await expect(page.getByTestId("auth-host-latency")).toContainText(/^\d+ ms$/);
    await expect(page.getByTestId("auth-host-version")).toHaveText("v1.50.1");

    const stripFont = await strip.evaluate((el) => getComputedStyle(el).fontFamily);
    expect(stripFont).toMatch(/IBM Plex Mono/i);

    const h1Style = await page
      .getByRole("heading", { level: 1, name: "Sign in" })
      .evaluate((el) => {
        const s = getComputedStyle(el);
        return { fontFamily: s.fontFamily, fontSize: parseFloat(s.fontSize) };
      });
    expect(h1Style.fontFamily).toMatch(/Big Shoulders Display/i);
    expect(h1Style.fontSize).toBeGreaterThanOrEqual(32);

    // No fake passkey button when the server does not advertise WebAuthn passkeys.
    await expect(page.getByTestId("sign-in-with-passkey")).toHaveCount(0);
  });

  test("host status strip reports unreachable when /api/health returns an error", async ({
    page,
  }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });
    await page.route("**/api/health", async (route) => {
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ status: "error" }),
      });
    });

    await page.goto("/login");
    const strip = page.getByTestId("auth-host-strip");
    await expect(strip).toHaveAttribute("data-status", "unreachable");
    await expect(strip).toContainText("unreachable");
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`strikes through expired device code in place, replaces on click, and passes axe (${theme})`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: 1280, height: 800 });
      await setTheme(page, theme);
      await mockFeatures(page, {
        multi_user_enabled: true,
        local_login_enabled: true,
        auth_methods: ["plex", "local"],
        capabilities: { device_code: 1 },
      });

      let issueCount = 0;
      await page.route("**/api/auth/device-code", async (route) => {
        if (route.request().method() !== "POST") {
          await route.continue();
          return;
        }
        issueCount += 1;
        const now = Math.floor(Date.now() / 1000);
        if (issueCount === 1) {
          // Expires quickly so natural countdown hits 0 and transitions to expired in place.
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              code: "EXP-404",
              poll_token: "poll-short-ttl",
              expires_in_seconds: 1,
              expires_at: now + 1,
            }),
          });
        } else {
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              code: "NEW-777",
              poll_token: "poll-fresh-ttl",
              expires_in_seconds: 300,
              expires_at: now + 300,
            }),
          });
        }
      });

      await page.route("**/api/auth/device-code/*", async (route) => {
        const url = route.request().url();
        if (url.includes("poll-short-ttl")) {
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({ status: "expired" }),
          });
          return;
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            status: "pending",
            expires_at: Math.floor(Date.now() / 1000) + 300,
          }),
        });
      });

      await page.goto("/sign-in/code");

      const codeBox = page.getByTestId("device-code-value");
      await expect(codeBox).toHaveAttribute("data-code", "EXP-404");

      // Wait for the code to expire; old code stays visible and struck through in place.
      await expect(codeBox).toHaveAttribute("data-expired", "true", { timeout: 6000 });
      await expect(codeBox).toHaveAttribute("data-code", "EXP-404");
      await expect(codeBox).toHaveClass(/auc-code--expired/);

      const expiredTileStyle = await codeBox
        .locator(".auc-ch")
        .first()
        .evaluate((el) => {
          const s = getComputedStyle(el);
          return {
            fontFamily: s.fontFamily,
            fontSize: parseFloat(s.fontSize),
            textDecorationLine: s.textDecorationLine,
          };
        });
      expect(expiredTileStyle.fontFamily).toMatch(/IBM Plex Mono/i);
      expect(expiredTileStyle.fontSize).toBeGreaterThanOrEqual(28);
      expect(expiredTileStyle.textDecorationLine).toContain("line-through");

      // Zero WCAG 2.1 AA contrast or accessibility violations while expired.
      const axeExpired = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(axeExpired.violations).toEqual([]);

      // Clicking "Get a new code" replaces the struck-through code in place.
      const refreshBtn = page.getByTestId("device-code-refresh");
      await expect(refreshBtn).toHaveClass(/au-btn--primary/);
      await expect(refreshBtn).toContainText("Get a new code");
      await refreshBtn.click();

      await expect(codeBox).toHaveAttribute("data-code", "NEW-777");
      await expect(codeBox).toHaveAttribute("data-expired", "false");
      await expect(page.getByTestId("device-code-expiry-bar")).toBeVisible();
      await expect(page.getByTestId("device-code-status")).toContainText(/Waiting for approval/i);

      const activeDecoration = await codeBox
        .locator(".auc-ch")
        .first()
        .evaluate((el) => getComputedStyle(el).textDecorationLine);
      expect(activeDecoration).not.toContain("line-through");
    });
  }
});
