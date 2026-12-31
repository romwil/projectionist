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

test.describe("Code sign-in and /link approval (11h Part 2)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("navigates from /login to /sign-in/code, shows code, countdown, QR, refresh, and redirects on approval", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setTheme(page, "lights_down");
    await mockAuthUnauthenticated(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
      capabilities: { device_code: 1 },
    });

    let issueCount = 0;
    let pollCount = 0;
    let approved = false;
    const nowSec = Math.floor(Date.now() / 1000);

    await page.route("**/api/auth/device-code", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      issueCount += 1;
      const code = issueCount === 1 ? "K7Q-4ZP" : "M8R-5VN";
      const token = issueCount === 1 ? "poll_token_first_1234567890123456" : "poll_token_second_123456789012345";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          poll_token: token,
          code,
          qr_url: `/link?code=${code}`,
          expires_in_seconds: 295,
          expires_at: nowSec + 295,
          status: "pending",
        }),
      });
    });

    await page.route("**/api/auth/device-code/*", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      pollCount += 1;
      if (approved) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            status: "approved",
            authenticated: true,
            user: {
              id: "member-1",
              display_name: "Demo Member",
              role: "member",
              default_page: "explore",
            },
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "pending",
          expires_at: nowSec + 290,
          expires_in_seconds: 290,
        }),
      });
    });

    // Entry from /login
    await page.goto("/login");
    const codeLink = page.getByTestId("sign-in-with-code-link");
    await expect(codeLink).toBeVisible();
    await codeLink.click();

    await expect(page).toHaveURL(/\/sign-in\/code$/);
    await expect(page.getByRole("heading", { level: 1, name: "Approve this browser" })).toBeVisible();

    const codeBox = page.getByTestId("device-code-value");
    await expect(codeBox).toHaveAttribute("data-code", "K7Q-4ZP");
    await expect(codeBox.locator(".auc-ch")).toHaveCount(6);
    await expect(page.getByTestId("device-code-countdown")).toContainText(/^\d:\d{2}$/);
    await expect(page.getByTestId("device-code-qr").locator("svg")).toBeVisible();

    // Request a fresh code
    await page.getByTestId("device-code-refresh").click();
    await expect(codeBox).toHaveAttribute("data-code", "M8R-5VN");

    // Flip server poll response to approved and verify automatic redirect
    await page.unroute("**/api/auth/me");
    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          user: {
            id: "member-1",
            display_name: "Demo Member",
            role: "member",
            default_page: "explore",
          },
        }),
      });
    });
    approved = true;
    await expect(page).toHaveURL(/\/explore/, { timeout: 6000 });
    expect(pollCount).toBeGreaterThanOrEqual(1);
  });

  test("handles expired code cleanly and lets member request a fresh code", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await setTheme(page, "lights_down");
    await mockAuthUnauthenticated(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      auth_methods: ["plex", "local"],
      capabilities: { device_code: 1 },
    });

    let issueCount = 0;
    const nowSec = Math.floor(Date.now() / 1000);

    await page.route("**/api/auth/device-code", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      issueCount += 1;
      const code = issueCount === 1 ? "EXP-999" : "NEW-234";
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          poll_token: `poll_token_exp_${issueCount}_1234567890123456`,
          code,
          qr_url: `/link?code=${code}`,
          expires_in_seconds: 300,
          expires_at: nowSec + 300,
          status: "pending",
        }),
      });
    });

    await page.route("**/api/auth/device-code/*", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      if (issueCount === 1) {
        await route.fulfill({
          status: 410,
          contentType: "application/json",
          body: JSON.stringify({
            status: "expired",
            detail: "This sign-in code has expired. Request a new code.",
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "pending",
          expires_at: nowSec + 295,
          expires_in_seconds: 295,
        }),
      });
    });

    await page.goto("/sign-in/code");
    await expect(page.getByTestId("device-code-value")).toHaveAttribute("data-code", "EXP-999");

    // Next 2s poll returns 410 -> expired state with primary refresh button
    await expect(page.getByTestId("device-code-status")).toContainText(/expired/i, {
      timeout: 5000,
    });
    const refreshBtn = page.getByTestId("device-code-refresh");
    await expect(refreshBtn).toContainText("Get a new code");
    await expect(refreshBtn).toHaveClass(/au-btn--primary/);

    await refreshBtn.click();
    await expect(page.getByTestId("device-code-value")).toHaveAttribute("data-code", "NEW-234");
    await expect(page.getByTestId("device-code-status")).toContainText(/Waiting for approval/i);
  });

  test("/link redirects signed-out visitor to /login?next=/link and returns after login", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await mockAuthUnauthenticated(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["local"],
      capabilities: { device_code: 1 },
    });

    await page.goto("/link?code=K7Q-4ZP");
    await expect(page).toHaveURL(/\/login\?next=%2Flink%3Fcode%3DK7Q-4ZP/);
    await expect(page.getByTestId("login-page")).toBeVisible();
  });

  test("/link pre-fills code, shows errors inline, and confirms approval when signed in", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await mockFeatures(page, {
      multi_user_enabled: true,
      auth_methods: ["plex", "local"],
      capabilities: { device_code: 1 },
    });
    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          user: { id: "owner-1", display_name: "Sam Owner", role: "owner" },
        }),
      });
    });

    let approvedCode = "";
    await page.route("**/api/auth/device-code/look", async (route) => {
      const payload = route.request().postDataJSON() as { code?: string };
      if (payload?.code === "BAD-234") {
        await route.fulfill({
          status: 400,
          contentType: "application/json",
          body: JSON.stringify({
            detail: "That code is not valid. Check the code on the other screen or request a new one.",
          }),
        });
        return;
      }
      await route.fulfill({
        json: {
          kind: "browser",
          label: "Browser",
          code: payload?.code,
          asked_from: "home",
          asked_at: Date.now() / 1000,
          expires_at: Date.now() / 1000 + 300,
          needs: "",
        },
      });
    });
    await page.route("**/api/auth/device-code/approve", async (route) => {
      const payload = route.request().postDataJSON() as { code?: string };
      approvedCode = String(payload?.code || "");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "approved", label: "Browser" }),
      });
    });

    await page.goto("/link?code=K7Q-4ZP");
    await expect(page.getByRole("heading", { level: 1, name: "Sign in another device" })).toBeVisible();
    await expect(page.getByTestId("device-link-member")).toContainText("Sam Owner");

    const input = page.getByTestId("device-link-code-input");
    await expect(input).toHaveValue("K7Q-4ZP");

    // Invalid code shows inline error
    await input.fill("BAD234");
    await expect(input).toHaveValue("BAD-234");
    await page.getByTestId("device-link-approve").click();
    await expect(page.getByTestId("device-link-error")).toContainText("not valid");

    // Valid code approves cleanly
    await input.fill("k7q4zp");
    await expect(input).toHaveValue("K7Q-4ZP");
    await page.getByTestId("device-link-approve").click();
    expect(approvedCode).toBe("");
    await page.getByTestId("device-approval-approve").click();

    await expect(page.getByTestId("device-link-success")).toBeVisible();
    await expect(page.getByTestId("device-link-success")).toContainText("That browser is signed in");
    expect(approvedCode).toBe("K7Q-4ZP");

    // Can reset to approve another device
    await page.getByTestId("device-link-another").click();
    await expect(page.getByTestId("device-link-code-input")).toHaveValue("");
  });

  test("mobile viewport (390px) has zero horizontal overflow on /sign-in/code and /link", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockAuthUnauthenticated(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      auth_methods: ["plex", "local"],
      capabilities: { device_code: 1 },
    });
    const nowSec = Math.floor(Date.now() / 1000);
    await page.route("**/api/auth/device-code", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          poll_token: "poll_token_mobile_1234567890123456",
          code: "K7Q-4ZP",
          qr_url: "/link?code=K7Q-4ZP",
          expires_in_seconds: 300,
          expires_at: nowSec + 300,
          status: "pending",
        }),
      });
    });
    await page.route("**/api/auth/device-code/*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          status: "pending",
          expires_at: nowSec + 295,
          expires_in_seconds: 295,
        }),
      });
    });

    await page.goto("/sign-in/code");
    await expect(page.getByTestId("device-code-value")).toHaveAttribute("data-code", "K7Q-4ZP");
    const overflowCode = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflowCode).toBeLessThanOrEqual(1);

    // Check /link on mobile as signed-in member
    await page.unroute("**/api/auth/me");
    await page.route("**/api/auth/me", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          user: { id: "owner-1", display_name: "Sam Owner", role: "owner" },
        }),
      });
    });
    await page.goto("/link?code=K7Q-4ZP");
    await expect(page.getByTestId("device-link-code-input")).toBeVisible();
    const overflowLink = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflowLink).toBeLessThanOrEqual(1);
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`axe-core reports zero violations on /sign-in/code and /link in ${theme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: 1280, height: 800 });
      await setTheme(page, theme);
      await mockAuthUnauthenticated(page);
      await mockFeatures(page, {
        multi_user_enabled: true,
        auth_methods: ["plex", "local"],
        capabilities: { device_code: 1 },
      });
      const nowSec = Math.floor(Date.now() / 1000);
      await page.route("**/api/auth/device-code", async (route) => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            poll_token: "poll_token_axe_123456789012345678",
            code: "K7Q-4ZP",
            qr_url: "/link?code=K7Q-4ZP",
            expires_in_seconds: 300,
            expires_at: nowSec + 300,
            status: "pending",
          }),
        });
      });
      await page.route("**/api/auth/device-code/*", async (route) => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            status: "pending",
            expires_at: nowSec + 295,
            expires_in_seconds: 295,
          }),
        });
      });

      await page.goto("/sign-in/code");
      await expect(page.getByTestId("device-code-value")).toHaveAttribute("data-code", "K7Q-4ZP");
      const codeAudit = await new AxeBuilder({ page }).analyze();
      expect(codeAudit.violations, `/sign-in/code ${theme} axe violations`).toEqual([]);

      await page.unroute("**/api/auth/me");
      await page.route("**/api/auth/me", async (route) => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            authenticated: true,
            user: { id: "owner-1", display_name: "Sam Owner", role: "owner" },
          }),
        });
      });
      await page.goto("/link?code=K7Q-4ZP");
      await expect(page.getByTestId("device-link-code-input")).toBeVisible();
      const linkAudit = await new AxeBuilder({ page }).analyze();
      expect(linkAudit.violations, `/link ${theme} axe violations`).toEqual([]);
    });
  }
});
