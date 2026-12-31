import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

async function signIn(page: Page, user: Record<string, unknown> = {}) {
  await mockFeatures(page, { multi_user_enabled: true });
  await mockCuratorApis(page);
  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        user: {
          id: "member-1",
          display_name: "Member",
          role: "member",
          auth_method: "local",
          ...user,
        },
      }),
    });
  });
}

test.describe("You · Profile and Sign-in & devices", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("a new member sees the empty year line", async ({ page }) => {
    await signIn(page);
    await page.goto("/settings/profile");
    await expect(page.getByTestId("profile-year-empty")).toContainText("Your first film starts the count.");
    await expect(page.getByTestId("settings-password")).toHaveCount(0);
    await expect(page.getByTestId("sign-out-everywhere")).toHaveCount(0);
  });

  test("a Youth account shows the household limit and hides Change curator", async ({ page }) => {
    await signIn(page, { is_youth: true, role: "member" });
    await page.route("**/api/me/profile", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          year: 2026,
          films: 0,
          episodes: 0,
          hours: 0,
          recent_titles: [],
          badges: 0,
          curator_note: "",
          member_since: 1_700_000_000,
          youth_limit: "PG-13",
        }),
      });
    });
    await page.goto("/settings/profile");
    await expect(page.getByTestId("profile-youth-limit")).toContainText("Your household allows titles up to PG-13.");
    await expect(page.getByTestId("profile-curator-change")).toHaveCount(0);
  });

  test("password change opens from Sign-in & devices", async ({ page }) => {
    await signIn(page);
    await page.goto("/settings/devices");
    await expect(page.getByTestId("settings-devices-header")).toBeVisible();
    await expect(page.getByTestId("sign-in-this-one")).toBeVisible();
    await page.getByTestId("password-open").click();
    await expect(page.getByTestId("password-sheet")).toBeVisible();
    await expect(page.getByTestId("current-password-input")).toBeVisible();
    await page.getByTestId("password-sheet-close").click();
    await expect(page.getByTestId("password-sheet")).toHaveCount(0);
    await expect(page.getByTestId("sign-out-everywhere")).toBeVisible();
  });

  test("sending a title to a TV starts from a library search", async ({ page }) => {
    await signIn(page);
    await page.route("**/api/devices", async (route) => {
      await route.fulfill({
        json: {
          devices: [
            {
              id: "tv-1",
              label: "Living room",
              kind: "tv",
              display_name: "Member",
              can_revoke: true,
              is_youth: false,
              created_at: 1_700_000_000,
            },
          ],
        },
      });
    });
    let sent: Record<string, unknown> | null = null;
    await page.route("**/api/devices/tv-1/throw", async (route) => {
      sent = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({ json: { status: "queued" } });
    });
    await page.goto("/settings/devices");
    await expect(page.getByText("Library rating key")).toHaveCount(0);
    await page.getByTestId("apple-tv-item").fill("Example");
    await page.getByTestId("apple-tv-search").click();
    await page.getByTestId("apple-tv-hit-rk-alien").click();
    await expect(page.getByTestId("apple-tv-picked")).toContainText("Alien");
    await page.getByRole("button", { name: "Send to this TV" }).click();
    await expect.poll(() => sent?.item_id).toBe("rk-alien");
  });
});
