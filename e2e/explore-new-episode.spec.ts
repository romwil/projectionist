import { expect, test, type Page } from "@playwright/test";

const SAMPLE_POSTER =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="450"><rect width="300" height="450" fill="#2b2620"/></svg>',
  );

const SAMPLE_BACKDROP =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="#20252f"/></svg>',
  );

async function setupExploreNewEpisodeMocks(
  page: Page,
  {
    newEpisodes = [],
  }: {
    newEpisodes?: Array<Record<string, any>>;
  } = {},
) {
  await page.addInitScript(() => {
    window.sessionStorage.clear();
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user: {
          id: "member-7",
          display_name: "Household Member",
          role: "member",
          ui_new_look: true,
          auto_confirm_adds: true,
        },
        features: {
          llm_configured: true,
          live_channels_enabled: false,
          live_channels_ready: false,
        },
      }),
    });
  });

  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          llm_configured: true,
          live_channels_enabled: false,
          live_channels_ready: false,
        },
        user: {
          id: "member-7",
          display_name: "Household Member",
          role: "member",
          ui_new_look: true,
          auto_confirm_adds: true,
        },
        capabilities: {},
      }),
    });
  });

  await page.route("**/api/library/feeds/hub*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        feed: "explore-hub",
        generated_at: 1700000000,
        cached: false,
        curator: { name: "The Professor", accent: "#E5A00D", initial: "T" },
        rails: {
          continue_watching: { items: [] },
          // Even when the household recently-added-episodes rail has a back-catalogue
          // download, Explore Continue watching must ignore it and use /feeds/new-episodes.
          recently_added_episodes: {
            items: [
              {
                id: 901,
                rating_key: "rk-vintage-show",
                play_rating_key: "rk-vintage-ep-1",
                media_type: "show",
                title: "Vintage Serial",
                year: 1994,
                episode_label: "S1E2 · Lost Reel",
                poster_url: SAMPLE_POSTER,
                backdrop_url: SAMPLE_BACKDROP,
                in_library: true,
              },
            ],
          },
          recently_added: {
            items: [
              {
                id: 201,
                rating_key: "rk-new-m1",
                media_type: "movie",
                title: "Amber Meridian",
                year: 2024,
                poster_url: SAMPLE_POSTER,
                backdrop_url: SAMPLE_BACKDROP,
                in_library: true,
              },
            ],
          },
          recent_releases: { items: [] },
          for_you: { items: [] },
          seasonal_spotlight: { items: [] },
          revisit_these: { items: [] },
          on_this_day: { items: [] },
          afterglow: { items: [] },
          unfinished: { items: [] },
        },
        overview: {},
        health: {},
      }),
    });
  });

  await page.route("**/api/library/feeds/pick-for-me*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [] }),
    });
  });

  await page.route("**/api/library/feeds/new-episodes*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        feed: "new-episodes",
        days: 30,
        items: newEpisodes,
        total: newEpisodes.length,
        offset: 0,
        limit: 50,
        has_more: false,
        note: null,
      }),
    });
  });
}

test.describe("Explore New episode cards (member-scoped feed)", () => {
  test("member with no progress sees no New episode badge even when recently-added-episodes is populated", async ({
    page,
  }) => {
    let newEpisodesRequested = false;
    await setupExploreNewEpisodeMocks(page, { newEpisodes: [] });
    page.on("request", (req) => {
      if (req.url().includes("/api/library/feeds/new-episodes")) {
        newEpisodesRequested = true;
      }
    });

    await page.goto("/explore");
    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    await expect.poll(() => newEpisodesRequested).toBe(true);

    await expect(page.getByTestId("ex-new-episode-badge")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-continue")).toHaveCount(0);
  });

  test("member with a newly aired episode sees the New episode badge in Continue watching", async ({
    page,
  }) => {
    await setupExploreNewEpisodeMocks(page, {
      newEpisodes: [
        {
          id: 902,
          rating_key: "rk-weekly-show",
          play_rating_key: "rk-weekly-ep-4",
          episode_rating_key: "rk-weekly-ep-4",
          card_kind: "new_episode",
          media_type: "show",
          title: "Weekly Drama",
          season_number: 1,
          episode_number: 4,
          episode_title: "Chapter Four",
          episode_label: "S1E4 · Chapter Four",
          poster_url: SAMPLE_POSTER,
          backdrop_url: SAMPLE_BACKDROP,
          in_library: true,
        },
      ],
    });

    await page.goto("/explore");
    await expect(page.getByTestId("ex-section-continue")).toBeVisible();
    await expect(page.getByTestId("ex-new-episode-badge")).toHaveCount(1);
    await expect(page.getByTestId("ex-section-continue")).toContainText("Weekly Drama");
    await expect(page.getByTestId("ex-section-continue")).toContainText("New episode");
  });
});
