import { expect, test } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

/**
 * design/specs/live-guide.md: every icon renders as a glyph. An icon missing from the
 * shipped Material Symbols subset draws its ligature name as letters ("share" showed as
 * an "S"), so the box comes out much wider than one glyph.
 */
test.describe("Live Guide icons (mocked)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  for (const [label, width, height] of [
    ["desktop", 1440, 900],
    ["phone", 390, 844],
  ] as const) {
    test(`no icon is wider than 1.3em (${label})`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.goto("/live?mode=guide");
      await expect(page.getByTestId("live-guide")).toBeVisible({ timeout: 15_000 });
      await page.evaluate(() => document.fonts.ready.then(() => undefined));
      const wide = await page.evaluate(() =>
        [...document.querySelectorAll<HTMLElement>(".material-symbols-outlined")]
          .filter((el) => el.offsetParent !== null)
          .map((el) => {
            const size = parseFloat(getComputedStyle(el).fontSize) || 16;
            // The icon box is clamped to 1em with overflow hidden, so measure the drawn text:
            // a missing ligature lays out as letters and overflows.
            const range = document.createRange();
            range.selectNodeContents(el);
            const width = Math.max(el.scrollWidth, range.getBoundingClientRect().width);
            return { text: el.textContent?.trim(), width, size };
          })
          .filter((icon) => icon.width > icon.size * 1.3),
      );
      expect(wide).toEqual([]);
    });
  }

  test("Title detail rating stars and icons render as glyphs (no icon wider than 1.3em)", async ({
    page,
  }) => {
    await page.route("**/api/features", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          features: { multi_user_enabled: true, plex_enabled: true },
          user: { id: "u-owner", display_name: "Alex", role: "owner", ui_new_look: true },
          capabilities: { rooms: false, session_object: false },
        }),
      }),
    );
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          multi_user_enabled: true,
          user: { id: "u-owner", display_name: "Alex", role: "owner", ui_new_look: true },
        }),
      }),
    );
    await page.route("**/api/title/*/*/relations*", (route) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) }),
    );
    await page.route("**/api/title/*/*", (route) => {
      if (route.request().url().includes("/relations")) return route.continue();
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Harbor Watch",
          year: 2022,
          tmdb_id: 90101,
          rating_key: "rk-90101",
          in_library: true,
          overview: "A hydrographer tracks a fogbound beacon.",
          genres: ["Drama"],
          runtime_minutes: 112,
          user_stars: 3,
        }),
      });
    });

    await page.setViewportSize({ width: 1440, height: 960 });
    await page.goto("/title/movie/90101");
    await expect(page.getByTestId("td-rating-picker")).toBeVisible({ timeout: 15_000 });
    await page.evaluate(() => document.fonts.ready.then(() => undefined));

    const stars = page.locator('[data-testid="td-rating-picker"] .material-symbols-outlined');
    await expect(stars).toHaveCount(5);

    const wide = await page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>(".material-symbols-outlined")]
        .filter((el) => el.offsetParent !== null)
        .map((el) => {
          const size = parseFloat(getComputedStyle(el).fontSize) || 16;
          const range = document.createRange();
          range.selectNodeContents(el);
          const width = Math.max(el.scrollWidth, range.getBoundingClientRect().width);
          return { text: el.textContent?.trim(), width, size };
        })
        .filter((icon) => icon.width > icon.size * 1.3),
    );
    expect(wide).toEqual([]);
  });
});
