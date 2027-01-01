import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Members (design/boards/settings-admin/admin-members): Member, Curator,
// Last sign-in, Devices, Status and an overflow menu; pending invites are rows.

// Pin the browser clock to midday so `now - 7200` always falls on the same
// calendar day as `now` (otherwise runs between 00:00 and 01:59 UTC format as
// "Yesterday" instead of "2 h ago").
const FIXED_NOW = new Date(2026, 11, 4, 15, 0, 0);
const now = FIXED_NOW.getTime() / 1000;
const users = [
  {
    id: "member-a",
    display_name: "Member A",
    role: "member",
    is_youth: false,
    disabled: false,
    last_login_at: now - 7200,
    auth_method: "local",
  },
  {
    id: "member-b",
    display_name: "Member B",
    role: "member",
    is_youth: true,
    disabled: false,
    last_login_at: null,
    auth_method: "plex",
  },
];

test.describe("Admin → Members", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.clock.setFixedTime(FIXED_NOW);
    await page.setViewportSize({ width: 1440, height: 900 });
    // The e2e server is single-user; the table shows when household login is on.
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      const body = await response.json();
      body.features = { ...(body.features || {}), multi_user_enabled: true };
      return route.fulfill({ response, json: body });
    });
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ json: { authenticated: true, user: { id: "owner-1", role: "owner", display_name: "Owner" } } }),
    );
    await page.route("**/api/users", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ json: { items: users, count: users.length } })
        : route.fallback(),
    );
    await page.route("**/api/admin/invites?status=pending", (route) =>
      route.fulfill({
        json: {
          items: [
            {
              id: "inv-1",
              status: "pending",
              expires_at: now + 6 * 86400,
              role: "member",
              is_youth: false,
              email: null,
              allowed_methods: [],
            },
          ],
          count: 1,
        },
      }),
    );
  });

  test("on a phone each member fits the screen and the menu opens", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/admin/people/members");
    const row = page.getByTestId("user-row-member-a");
    await expect(row).toContainText("2 h ago");
    await expect(page.getByTestId("user-status-member-a")).toBeInViewport();
    await row.locator("summary").click();
    await expect(row.locator(".members-menu-panel")).toBeInViewport({ ratio: 1 });
    const over = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(over).toBeLessThanOrEqual(0);
  });

  test("the table has the board's columns, pills and an invite row", async ({
    page,
  }) => {
    await page.goto("/admin/household");
    const table = page.getByTestId("users-table");
    await expect(table.locator("thead th")).toHaveText([
      "Member",
      "Curator",
      "Last sign-in",
      "Devices",
      "Status",
      "More",
    ]);
    await expect(page.getByTestId("user-row-member-a")).toContainText(
      "2 h ago",
    );
    await expect(page.getByTestId("user-status-member-a")).toHaveText("Active");
    await expect(page.getByTestId("user-status-member-b")).toHaveText(
      "Youth-safe",
    );
    await expect(page.getByTestId("user-row-member-b")).toContainText(
      "Youth · up to",
    );
    await expect(page.getByTestId("invite-row-inv-1")).toContainText(
      "Invite sent",
    );
    await expect(page.getByTestId("members-invite")).toHaveAttribute(
      "href",
      /\/admin\/people\/invites/,
    );
  });

  test("the overflow menu holds the member's actions and closes on Escape", async ({
    page,
  }) => {
    await page.goto("/admin/household");
    await expect(page.getByTestId("user-remove-member-a")).toBeHidden();
    await page.getByTestId("user-menu-button-member-a").click();
    await expect(page.getByTestId("user-youth-mode-member-a")).toBeVisible();
    await expect(
      page.getByTestId("user-autoconfirm-adds-member-a"),
    ).toBeVisible();
    await expect(
      page.getByTestId("user-reset-password-member-a"),
    ).toBeVisible();
    await expect(page.getByTestId("user-remove-member-a")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("user-remove-member-a")).toBeHidden();
    await page.getByTestId("user-menu-button-member-b").click();
    await expect(page.getByTestId("user-reset-password-member-b")).toHaveCount(
      0,
    );
    await expect(
      page.getByTestId("user-autoconfirm-adds-member-b"),
    ).toHaveCount(0);
  });
});
