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
  await page.route("**/api/auth/device-code/look", (route) =>
    route.fulfill({
      json: {
        kind: "tv",
        label: "Living room",
        code: "ABCD-EFGH",
        asked_from: "home",
        asked_at: Date.now() / 1000,
        expires_at: Date.now() / 1000 + 300,
        needs: "",
      },
    }),
  );
  await page.route("**/api/devices/pair/claim", (route) => {
    approved = true;
    return route.fulfill({ json: { status: "claimed", device_id: tv.id, label: tv.label } });
  });
  await page.goto("/settings/apple-tv");
  await page.getByTestId("apple-tv-code").fill("ABCD-EFGH");
  await page.getByTestId("apple-tv-claim-submit").click();
  await expect(page.getByTestId("device-approval-what")).toHaveText("Apple TV · “Living room”");
  await page.getByTestId("device-approval-approve").click();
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
    await page.clock.install();
    let answer: ((route: Route) => Promise<void>) | null = null;
    let asked = 0;
    let looks = 0;
    page.on("request", (request) => {
      if (request.url().endsWith("/api/devices")) looks += 1;
    });
    await page.route("**/api/devices/tv-1/revoke", async (route) => {
      asked += 1;
      if (answer) await answer(route);
    });
    await open(page, null);
    const status = page.getByTestId("apple-tv-claim-status");
    const error = page.getByTestId("apple-tv-claim-error");
    const cancel = page.getByTestId("apple-tv-claim-cancel");

    // One that fails can be tried again, and the page keeps watching.
    answer = (route) => route.fulfill({ status: 503, json: { detail: "Busy" } });
    await cancel.click();
    await expect(error).toBeVisible();
    await expect(status).toContainText("Waiting for the TV");

    // While it is on its way, nothing else can change the outcome.
    let release = () => {};
    const held = new Promise<void>((resolve) => (release = resolve));
    // The first try got through and only its answer was lost, so this one finds nothing.
    answer = async (route) => {
      await held;
      await route.fulfill({ status: 404, json: { detail: "Not paired" } });
    };
    await cancel.click();
    await expect(cancel).toBeDisabled();
    const before = looks;
    await page.clock.runFor(10_000);
    expect(looks).toBe(before);
    release();

    await expect(status).toContainText("Cancelled");
    await expect(error).toHaveCount(0);
    await expect(cancel).toHaveCount(0);
    await expect(page.getByTestId("apple-tv-code")).toBeEnabled();
    await page.clock.runFor(6 * 60_000);
    await expect(status).toContainText("Cancelled");
    expect(asked).toBe(2);
  });
});
