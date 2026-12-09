import { expect, test, type Page } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

// Household messages (design/specs/system.md §3): the banner under the top bar,
// "From <name>:", closed per member.

const MESSAGE = {
  id: "msg-1",
  notification_id: "n-1",
  body: "Movie night moves to Saturday this week.",
  from_name: "Owner",
  created_at: 1_700_000_000,
  expires_at: 1_700_604_800,
  read: false,
  banner: true,
};

async function setUp(page: Page, { newLook = true, items = [MESSAGE] } = {}) {
  await mockFeatures(page, { multi_user_enabled: true });
  await mockAuthUser(page, { id: "member-1", display_name: "Member", role: "member", ui_new_look: newLook } as never);
  const dismissed: string[] = [];
  await page.route("**/api/household-messages", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items }) });
  });
  await page.route("**/api/household-messages/*/dismiss", async (route) => {
    dismissed.push(route.request().url());
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ dismissed: true }) });
  });
  return dismissed;
}

test.describe("Household message banner", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("shows under the top bar and closes for this member", async ({ page }) => {
    const dismissed = await setUp(page);
    await page.goto("/explore");
    const banner = page.getByTestId("household-banner");
    await expect(banner).toContainText("From Owner:");
    await expect(banner).toContainText("Movie night moves to Saturday this week.");
    const bar = await page.getByTestId("primary-topbar").boundingBox();
    const box = await banner.boundingBox();
    expect(box!.y).toBeGreaterThanOrEqual(bar!.y + bar!.height - 1);
    await page.getByTestId("household-banner-close").click();
    await expect(banner).toHaveCount(0);
    await expect.poll(() => dismissed.length).toBe(1);
    expect(dismissed[0]).toContain("/api/household-messages/msg-1/dismiss");
  });

  test("nothing shows when the banner was closed or there's no message", async ({ page }) => {
    await setUp(page, { items: [{ ...MESSAGE, banner: false }] });
    await page.goto("/explore");
    await expect(page.getByTestId("primary-topbar")).toBeVisible();
    await expect(page.getByTestId("household-banner")).toHaveCount(0);
  });
});
