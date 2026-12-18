/**
 * Live Studio phase 4 in the Watch player: the station ID card before a programme,
 * and the break card when a channel shows the up-next card only. Mocked app,
 * placeholder names only.
 */
import { expect, test, type Page } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

async function mockTune(page: Page, body: Record<string, unknown>) {
  await page.route("**/api/live-channels/tune", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        source: "projectionist",
        stream_url: "",
        rating_key: "",
        offset_ms: 0,
        ...body,
      }),
    });
  });
}

test.describe("Live Studio · station IDs and breaks in Watch", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {
      live_channels_enabled: true,
      live_channels_ready: true,
      user: { id: "owner-1", display_name: "Owner", role: "owner" },
    });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("a station ID shows the logo, name, number and what's up next", async ({
    page,
  }) => {
    const startsAt = Date.now() / 1000 + 60;
    await mockTune(page, {
      is_flex: true,
      slate: true,
      ends_at: startsAt,
      next_title: "Show A",
      ident: {
        name: "Example Noir",
        number: 104,
        logo_url: "",
        up_next: "Show A",
        starts_at: startsAt,
      },
    });
    await page.goto("/live?mode=watch");
    const card = page.getByTestId("live-ident");
    await expect(card).toBeVisible({ timeout: 15_000 });
    await expect(card).toContainText("Example Noir");
    await expect(card).toContainText("EN");
    await expect(card).toContainText(/104 · Up next \d{1,2}:\d\d · Show A/);
    await expect(page.getByTestId("live-flex-slate")).toHaveCount(0);
  });

  test("a break with the up-next card only says when the programme is back", async ({
    page,
  }) => {
    await mockTune(page, {
      is_flex: true,
      break: true,
      slate: true,
      ends_at: Date.now() / 1000 + 90,
      next_title: "Show A",
      slate_copy: "Back after the break: Show A",
      reason: "card_only",
    });
    await page.goto("/live?mode=watch");
    await expect(page.getByTestId("live-flex-slate")).toContainText(
      "Back after the break: Show A",
      {
        timeout: 15_000,
      },
    );
  });
});
