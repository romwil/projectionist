import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const SAMPLE_POSTER =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="450"><rect width="300" height="450" fill="#2b2620"/></svg>',
  );

const IN_PROGRESS = {
  id: 11,
  rating_key: "rk-progress-1",
  play_rating_key: "rk-progress-1",
  media_type: "movie",
  title: "Placeholder Feature",
  year: 2018,
  poster_url: SAMPLE_POSTER,
  backdrop_url: SAMPLE_POSTER,
  view_offset_ms: 1_800_000,
  duration_ms: 5_400_000,
  progress_pct: 33,
  in_library: true,
};

const NEW_EPISODE = {
  id: 22,
  rating_key: "rk-show-1",
  play_rating_key: "rk-ep-4",
  episode_rating_key: "rk-ep-4",
  card_kind: "new_episode",
  media_type: "show",
  title: "Placeholder Series",
  show_title: "Placeholder Series",
  season_number: 1,
  episode_number: 4,
  episode_title: "Chapter Four",
  poster_url: SAMPLE_POSTER,
  backdrop_url: SAMPLE_POSTER,
  in_library: true,
};

function completeHub() {
  return {
    feed: "explore-hub",
    generated_at: 1_700_000_000,
    cached: true,
    warming: false,
    rails: {
      continue_watching: { items: [IN_PROGRESS], total: 1, pending: false },
      recently_added: { items: [], total: 0 },
      recently_added_episodes: { items: [], total: 0 },
      recent_releases: { items: [], total: 0 },
      for_you: { items: [], total: 0 },
      seasonal_spotlight: { items: [], total: 0 },
      revisit_these: { items: [], total: 0 },
      on_this_day: { items: [], total: 0 },
      afterglow: { items: [], total: 0 },
      unfinished: { items: [], total: 0 },
    },
    overview: {},
    health: {},
  };
}

function warmingHub() {
  return {
    ...completeHub(),
    cached: true,
    stale: true,
    warming: true,
    rails: {
      ...completeHub().rails,
      continue_watching: { items: [], total: 0, pending: true },
      recently_added: {
        items: [
          {
            id: 33,
            rating_key: "rk-new-1",
            media_type: "movie",
            title: "Placeholder Arrival",
            year: 2024,
            poster_url: SAMPLE_POSTER,
            in_library: true,
          },
        ],
        total: 1,
        pending: false,
      },
    },
  };
}

async function mockLibraryShell(page: Page) {
  await page.route("**/api/library/aggregate**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ buckets: [] }),
    });
  });
  await page.route("**/api/library/query**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total_matched: 1,
        returned: 1,
        offset: 0,
        has_more: false,
        items: [
          {
            id: 44,
            rating_key: "rk-lib-1",
            title: "Placeholder Library Title",
            year: 2001,
            media_type: "movie",
            poster_url: SAMPLE_POSTER,
            in_library: true,
          },
        ],
      }),
    });
  });
  await page.route("**/api/watchlist**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], count: 0 }),
    });
  });
  await page.route("**/api/lists**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ lists: [], items: [], count: 0 }),
    });
  });
  await page.route("**/api/collections**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ collections: [], count: 0 }),
    });
  });
  await page.route("**/api/library/pages**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ pages: [], items: [], count: 0 }),
    });
  });
}

test.describe("Continue watching after Library", () => {
  test("returning from Library keeps in-progress titles beside new episodes", async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { multi_user_enabled: true, live_channels_enabled: false });
    await mockAuthUser(page, {
      id: "member-7",
      display_name: "Household Member",
      role: "member",
    });
    await mockLibraryShell(page);

    let serveWarmingHub = false;
    await page.route("**/api/library/feeds/hub**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(serveWarmingHub ? warmingHub() : completeHub()),
      });
    });
    await page.route("**/api/library/feeds/new-episodes**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ feed: "new-episodes", items: [NEW_EPISODE], total: 1 }),
      });
    });
    await page.route("**/api/library/feeds/pick-for-me**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [] }),
      });
    });

    await page.goto("/explore");
    const rail = page.getByTestId("ex-section-continue");
    await expect(rail).toBeVisible();
    await expect(rail).toContainText("Placeholder Feature");
    await expect(rail).toContainText("Placeholder Series");
    await expect(rail.getByTestId("ex-continue-card-resume")).toHaveCount(1);
    await expect(rail.getByTestId("ex-new-episode-badge")).toHaveCount(1);

    await page.getByTestId("primary-topbar").getByRole("link", { name: "Library" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Library" })).toBeVisible();
    serveWarmingHub = true;

    await page.getByTestId("primary-topbar").getByRole("link", { name: "Explore" }).click();
    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    await expect(rail).toBeVisible();
    await expect(rail).toContainText("Placeholder Feature");
    await expect(rail).toContainText("Placeholder Series");
    await expect(rail.getByTestId("ex-continue-card-resume")).toHaveCount(1);
    await expect(rail.getByTestId("ex-new-episode-badge")).toHaveCount(1);
  });
});
