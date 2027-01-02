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

test.describe("Sign in screen (11h)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockAuthUnauthenticated(page);
  });

  test("renders desktop two-column board layout, projector strike, and lands focus on primary button", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setTheme(page, "lights_down");
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });

    await page.goto("/login");
    await expect(page.getByTestId("login-page")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Sign in" })).toBeVisible();

    const brand = page.getByTestId("auth-signin-brand");
    const card = page.getByTestId("auth-signin-card");
    await expect(brand).toBeVisible();
    await expect(card).toBeVisible();

    const brandBox = await brand.boundingBox();
    const cardBox = await card.boundingBox();
    expect(brandBox).not.toBeNull();
    expect(cardBox).not.toBeNull();
    // Two columns side-by-side at 1440px: 640px left showcase, 440px right card.
    expect(Math.round(brandBox!.width)).toBe(640);
    expect(Math.round(cardBox!.width)).toBe(440);
    expect(cardBox!.x).toBeGreaterThanOrEqual(brandBox!.x + brandBox!.width);

    // Projector illustration + wordmark + tagline + connection status.
    await expect(brand.getByTestId("projector-illustration")).toBeVisible();
    await expect(brand).toContainText("Projectionist");
    await expect(brand).toContainText("Lights down. You're home.");
    await expect(brand).not.toContainText("household's own collection");
    await expect(page.getByTestId("auth-signin-status")).toContainText("connected");

    // Lamp strike animation runs when motion is allowed.
    const lampAnim = await brand
      .locator(".fx-lamp")
      .first()
      .evaluate((el) => getComputedStyle(el).animationName);
    expect(lampAnim).toContain("fx-strike");

    // Default server has no passkey or device_code yet: no dead controls, Plex is primary.
    await expect(page.getByTestId("sign-in-with-passkey")).toHaveCount(0);
    await expect(page.getByTestId("sign-in-with-code-link")).toHaveCount(0);
    const plexBtn = page.getByTestId("sign-in-with-plex");
    await expect(plexBtn).toBeVisible();
    await expect(plexBtn).toContainText("Continue with Plex");
    await expect(plexBtn).toHaveClass(/au-btn--primary/);
    await expect(plexBtn).toBeFocused();

    // Local password stays tucked behind the "Username and password" button until clicked.
    await expect(page.getByTestId("local-username")).toHaveCount(0);
    const localToggle = page.getByTestId("local-login-toggle");
    await expect(localToggle).toBeVisible();
    await expect(localToggle).toContainText("Username and password");
    await localToggle.click();
    await expect(page.getByTestId("local-username")).toBeVisible();
    await expect(page.getByTestId("local-password")).toBeVisible();
  });

  test("hides passkey on an IP address and makes the next method primary", async ({
    page,
  }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["passkey", "plex", "local"],
    });

    await page.goto("/login");
    await expect(page.getByTestId("sign-in-with-passkey")).toHaveCount(0);
    const plexBtn = page.getByTestId("sign-in-with-plex");
    await expect(plexBtn).toBeVisible();
    await expect(plexBtn).toHaveClass(/au-btn--primary/);
    await expect(plexBtn).toBeFocused();
  });

  test("renders full board stack when passkey, Plex, SSO, local, and device code are advertised", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockFeatures(page, {
      multi_user_enabled: true,
      oidc_enabled: true,
      local_login_enabled: true,
      auth_methods: ["passkey", "plex", "oidc", "local"],
      capabilities: { device_code: 1 },
    });

    const port = process.env.E2E_PORT || "8799";
    await page.goto(`http://localhost:${port}/login`);
    await expect(page.getByTestId("sign-in-with-passkey")).toBeVisible();
    await expect(page.getByTestId("sign-in-with-passkey")).toHaveClass(/au-btn--primary/);
    await expect(page.getByTestId("sign-in-with-passkey")).toBeFocused();
    await expect(page.getByTestId("sign-in-with-plex")).toHaveClass(/au-btn--ghost/);
    await expect(page.getByTestId("oidc-login-button")).toContainText("Single sign-on");
    await expect(page.getByTestId("local-login-toggle")).toContainText("Username and password");

    const codeLink = page.getByTestId("sign-in-with-code-link");
    await expect(codeLink).toBeVisible();
    await expect(codeLink).toHaveAttribute("href", "/sign-in/code");
    await expect(page.getByTestId("invite-link-toggle")).toContainText("I have an invite");
    await expect(page.getByTestId("need-invite-toggle")).toContainText("Ask for access");
    const codeBox = await codeLink.boundingBox();
    const inviteBox = await page.getByTestId("invite-link-toggle").boundingBox();
    expect(codeBox).not.toBeNull();
    expect(inviteBox).not.toBeNull();
    expect(codeBox!.y).toBeLessThan(inviteBox!.y);
  });

  test("shows danger-outlined inline error row on failed sign-in and supports invite paste", async ({
    page,
  }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });
    await page.route("**/api/auth/local/login", async (route) => {
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Invalid username or password." }),
      });
    });

    await page.goto("/login");
    await page.getByTestId("local-login-toggle").click();
    await page.getByTestId("local-username").fill("member.demo");
    await page.getByTestId("local-password").fill("wrong-pass");
    await page.getByTestId("local-login-submit").click();

    const errRow = page.getByTestId("auth-signin-error");
    await expect(errRow).toBeVisible();
    await expect(errRow).toHaveAttribute("role", "alert");
    await expect(errRow).toContainText("Invalid username or password.");

    // Pasting an invite link navigates cleanly to /join?token=...
    await page.getByTestId("invite-link-toggle").click();
    await page.getByTestId("invite-link-input").fill("https://example.test/join?token=demo-invite-42");
    await page.getByTestId("invite-link-submit").click();
    await expect(page).toHaveURL(/\/join\?token=demo-invite-42$/);
  });

  test("a wrong code can be corrected, and a one-time code leads to a new setup", async ({
    page,
  }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });
    const sent: (string | undefined)[] = [];
    await page.route("**/api/auth/local/login", async (route) => {
      const code = route.request().postDataJSON().code as string | undefined;
      sent.push(code);
      const body = !code
        ? { detail: "A sign-in code is required." }
        : code === "DEMO-CODE"
          ? {
              detail: "Set up a sign-in code to finish signing in.",
              secret: "DEMOSECRET",
              recovery_codes: ["AAAA-BBBB"],
            }
          : { detail: "That sign-in code isn't valid." };
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify(body),
      });
    });

    await page.goto("/login");
    await page.getByTestId("local-login-toggle").click();
    await page.getByTestId("local-username").fill("owner.demo");
    await page.getByTestId("local-password").fill("demo-pass");
    const submit = page.getByTestId("local-login-submit");
    const code = page.getByTestId("local-sign-in-code");
    const error = page.getByTestId("auth-signin-error");
    await submit.click();
    // Recovery and one-time codes have letters, so no numbers-only keypad.
    await expect(code).not.toHaveAttribute("inputmode", "numeric");
    await code.fill("000000");
    await submit.click();
    await expect(error).toContainText("That sign-in code isn't valid.");
    await expect(code).toBeVisible();
    await code.fill("DEMO-CODE");
    await submit.click();
    await expect(page.getByTestId("sign-in-code-secret")).toContainText("DEMOSECRET");
    await expect(page.getByTestId("sign-in-recovery-codes")).toContainText("AAAA-BBBB");
    await expect(code).toHaveValue("");
    expect(sent).toEqual([undefined, "000000", "DEMO-CODE"]);
  });

  test("stacks into a compact top band on mobile (390x844) with zero horizontal overflow", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });

    await page.goto("/login");
    await expect(page.getByTestId("login-page")).toBeVisible();

    const brandBox = await page.getByTestId("auth-signin-brand").boundingBox();
    const cardBox = await page.getByTestId("auth-signin-card").boundingBox();
    expect(brandBox).not.toBeNull();
    expect(cardBox).not.toBeNull();
    // Stacked vertically: card sits below the compact showcase band.
    expect(cardBox!.y).toBeGreaterThanOrEqual(brandBox!.y + brandBox!.height);
    expect(brandBox!.height).toBeLessThanOrEqual(220);

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
  });

  test("turns off projector lamp strike animation under prefers-reduced-motion", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockFeatures(page, { multi_user_enabled: true, auth_methods: ["plex"] });

    await page.goto("/login");
    await expect(page.getByTestId("login-page")).toBeVisible();
    const lampAnim = await page
      .getByTestId("auth-signin-brand")
      .locator(".fx-lamp")
      .first()
      .evaluate((el) => getComputedStyle(el).animationName);
    expect(lampAnim).toBe("none");
  });

  for (const theme of [
    { stored: "lights_down" as const, attr: "lights-down" },
    { stored: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`passes axe WCAG 2 A/AA in ${theme.attr}`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await setTheme(page, theme.stored);
      await mockFeatures(page, {
        multi_user_enabled: true,
        local_login_enabled: true,
        oidc_enabled: true,
        auth_methods: ["plex", "oidc", "local"],
        capabilities: { device_code: 1 },
      });

      await page.goto("/login");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await expect(page.getByTestId("login-page")).toBeVisible();
      await page.evaluate(() => document.fonts.ready.then(() => undefined));

      const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
      const blocking = results.violations
        .filter((v) => v.impact === "serious" || v.impact === "critical")
        .map((v) => ({
          id: v.id,
          impact: v.impact,
          help: v.help,
          targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")),
          summary: v.nodes[0]?.failureSummary,
        }));
      expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
    });
  }
});
