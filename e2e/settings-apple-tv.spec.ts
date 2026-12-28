import { expect, test, type Page, type Route } from "@playwright/test";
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

  test("keeps looking for a slow TV, and says so when it never comes", async ({ page }) => {
    await page.clock.install();
    await open(page, null);
    const status = page.getByTestId("apple-tv-claim-status");
    await expect(status).toContainText("Waiting for the TV");
    await page.clock.runFor(60_000);
    await expect(status).toContainText("Waiting for the TV");
    // One TV at a time, so Cancel always means the one on its way.
    await expect(page.getByTestId("apple-tv-code")).toBeDisabled();

    // A list that could not be read says nothing about the TV.
    const broken = (route: Route) => route.fulfill({ status: 503, json: { detail: "Busy" } });
    await page.route("**/api/devices", broken);
    await page.clock.fastForward(5 * 60_000);
    await expect(page.getByText("Busy")).toBeVisible();
    await expect(status).toContainText("Waiting for the TV");
    await page.unroute("**/api/devices", broken);
    await page.clock.runFor(3_000);

    await expect(status).toContainText("did not pick up its sign-in");
    await expect(page.getByTestId("apple-tv-code")).toBeEnabled();
    await expect(page.getByTestId("apple-tv-empty")).toBeVisible();
  });

  test("an approval can be cancelled while the TV is on its way", async ({ page }) => {
    let cancelled = 0;
    await page.route("**/api/devices/tv-1/revoke", (route) => {
      cancelled += 1;
      if (cancelled === 1) return route.fulfill({ status: 503, json: { detail: "Busy" } });
      return route.fulfill({ json: { status: "revoked", device_id: tv.id } });
    });
    await open(page, null);
    // A cancel that fails can be tried again.
    await page.getByTestId("apple-tv-claim-cancel").click();
    await expect(page.getByTestId("apple-tv-claim-error")).toBeVisible();
    await page.getByTestId("apple-tv-claim-cancel").click();
    await expect(page.getByTestId("apple-tv-claim-status")).toContainText("Cancelled");
    await expect(page.getByTestId("apple-tv-claim-cancel")).toHaveCount(0);
    await expect(page.getByTestId("apple-tv-code")).toBeEnabled();
    expect(cancelled).toBe(2);
  });
});
