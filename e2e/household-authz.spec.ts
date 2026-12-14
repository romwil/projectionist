/**
 * Household authz e2e (M9): local login, OIDC entrypoint, member Admin deny.
 * Mocked against the Playwright temp server — no live IdP / QA sidecar required.
 * The generated route matrix (anonymous, guest, Youth, member, other member, owner)
 * runs in tests/test_authz_matrix.py. This file checks the same roles on the shell.
 */
import { expect, test } from "@playwright/test";
import {
  mockAuthUnauthenticated,
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLocalLogin,
  mockOidcAuthorize,
  mockSetupStatus,
  resetMockCertifications,
} from "./fixtures/api-mocks";

test.describe("Household authz", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    // Static setup status avoids the shared mock's route.fetch() race on /admin navigations.
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
  });

  test("local login reaches Explore home", async ({ page }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["local"],
      auth_mode: "local",
    });
    await mockLocalLogin(page, {
      id: "local-1",
      display_name: "Household Local",
      role: "owner",
    });

    await page.goto("/login");
    await expect(page.getByTestId("login-page")).toBeVisible();
    await expect(page.getByTestId("local-login-section")).toBeVisible();
    await page.getByTestId("local-username").fill("house.local");
    await page.getByTestId("local-password").fill("not-a-real-password");
    await page.getByTestId("local-login-submit").click();

    await expect(page).toHaveURL(/\/explore$/);
    await expect(page.getByTestId("explore-page")).toBeVisible();
    await expect(page.getByTestId("login-page")).toHaveCount(0);
  });

  test("OIDC button appears and starts authorize redirect", async ({ page }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      oidc_enabled: true,
      auth_methods: ["oidc"],
      auth_mode: "oidc",
      oidc_provider_name: "Home IdP",
    });
    // UX-011: the door stays blank until it knows the visitor is signed out.
    await mockAuthUnauthenticated(page);
    await mockOidcAuthorize(page, "https://idp.example.test/authorize?client_id=projectionist");

    await page.goto("/login");
    await expect(page.getByTestId("oidc-login-section")).toBeVisible();
    await expect(page.getByTestId("oidc-login-button")).toContainText("Home IdP");

    // Abort navigation after the authorize call so we stay in Playwright control.
    await page.route("https://idp.example.test/**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "text/plain",
        body: "oidc-authorize-ok",
      });
    });
    await page.getByTestId("oidc-login-button").click();
    await expect(page).toHaveURL(/idp\.example\.test/);
    await expect(page.getByText("oidc-authorize-ok")).toBeVisible();
  });

  test("member has no Admin menu link and /admin redirects to Settings", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, {
      id: "member-1",
      display_name: "Household Member",
      role: "member",
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await expect(page.getByTestId("chat-full-layout")).toBeVisible();
    await page.getByTestId("account-menu-button").click();
    await expect(page.getByTestId("account-menu")).toBeVisible();
    await expect(page.getByTestId("account-menu-admin")).toHaveCount(0);

    await page.goto("/admin");
    await expect(page).toHaveURL(/\/settings/);
    await expect(page.getByTestId("admin-layout")).toHaveCount(0);
  });

  test("youth has no Admin link and /admin redirects to Settings", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, {
      id: "youth-1",
      display_name: "Household Youth",
      role: "member",
      is_youth: true,
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await page.getByTestId("account-menu-button").click();
    await expect(page.getByTestId("account-menu")).toBeVisible();
    await expect(page.getByTestId("account-menu-admin")).toHaveCount(0);

    await page.goto("/admin");
    await expect(page).toHaveURL(/\/settings/);
    await expect(page.getByTestId("admin-layout")).toHaveCount(0);
  });

  test("another member has no Admin link", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, {
      id: "member-2",
      display_name: "Other Member",
      role: "member",
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await page.getByTestId("account-menu-button").click();
    await expect(page.getByTestId("account-menu")).toBeVisible();
    await expect(page.getByTestId("account-menu-admin")).toHaveCount(0);
  });

  test("owner still sees Admin and can open the shell", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, {
      id: "owner-1",
      display_name: "Household Owner",
      role: "owner",
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await page.getByTestId("account-menu-button").click();
    await expect(page.getByTestId("account-menu-admin")).toBeVisible();

    await page.getByTestId("account-menu-admin").click();
    await expect(page).toHaveURL(/\/admin/);
    await expect(page.getByTestId("admin-layout")).toBeVisible({ timeout: 30_000 });
  });
});
