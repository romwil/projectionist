import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures } from "./fixtures/api-mocks";

const tv = {
  id: "tv-1",
  label: "Living room",
  kind: "tv",
  user_id: "member-1",
  display_name: "Member",
  role: "member",
  is_youth: false,
  created_at: 1,
  can_revoke: true,
};

/** The TV joins the list after ``arrivesAfter`` looks; never when it is null. */
async function open(page: Page, arrivesAfter: number | null) {
  let approved = false;
  let looks = 0;
  await mockFeatures(page, { multi_user_enabled: true });
  await mockCuratorApis(page);
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      json: { authenticated: true, user: { id: "member-1", display_name: "Member", role: "member" } },
    }),
  );
  await page.route("**/api/devices", (route) => {
    if (approved) looks += 1;
    const here = approved && arrivesAfter !== null && looks > arrivesAfter;
    return route.fulfill({ json: { devices: here ? [tv] : [] } });
  });
  await page.route("**/api/devices/pair/claim", (route) => {
    approved = true;
    return route.fulfill({ json: { status: "claimed", device_id: tv.id, label: tv.label } });
  });
  await page.goto("/settings/apple-tv");
  await page.getByTestId("apple-tv-code").fill("ABCD-EFGH");
  await page.getByTestId("apple-tv-claim-submit").click();
}

test.describe("Settings → Apple TV", () => {
  test("says signed in once the TV has picked up its sign-in", async ({ page }) => {
    await open(page, 1);
    const status = page.getByTestId("apple-tv-claim-status");
    await expect(status).toContainText("Waiting for the TV");
    await expect(status).toHaveText("That Apple TV is signed in as you.");
    await expect(page.getByTestId("apple-tv-device-tv-1")).toBeVisible();
  });

  test("does not say signed in when the TV never comes", async ({ page }) => {
    await open(page, null);
    await expect(page.getByTestId("apple-tv-claim-status")).toHaveText(
      "Approved. The TV shows up here once it picks up its sign-in.",
      { timeout: 15_000 },
    );
    await expect(page.getByTestId("apple-tv-empty")).toBeVisible();
    await expect(page.getByTestId("apple-tv-code")).toBeEnabled();
  });
});
