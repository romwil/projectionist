import AxeBuilder from "@axe-core/playwright";
import { expectHeroArtwork, plainPng } from "./fixtures/hero-artwork";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockExploreHubPayload, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Explore hub", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("loads Explore rails, Related titles hub, and opens full title detail", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/explore");
    await expect(page.getByTestId("explore-page")).toBeVisible();
    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    await expect(page.getByTestId("ex-section-new")).toBeVisible();
    await expect(page.getByTestId("ex-section-new")).toContainText("Alien");

    await page.getByTestId("ex-header").getByRole("link", { name: "Related titles" }).click();
    await expect(page).toHaveURL(/\/explore\/related$/);
    await expect(page.getByTestId("related-titles-page")).toBeVisible();
    await expect(page.getByTestId("related-title-seed")).toBeVisible();
    await page.goto("/explore/plot-lab");
    await expect(page).toHaveURL(/\/explore\/related$/);

    await page.goto("/explore");
    await page.getByTestId("ex-section-new").getByRole("link", { name: /Alien/ }).first().click();
    await expect(page.getByTestId("title-detail-drawer")).toBeVisible();
    await page.getByTestId("title-detail-open-full").click();
    await expect(page).toHaveURL(/\/title\/movie\/348/);
    await expect(page.getByTestId("td-new-root")).toBeVisible();
  });

  test("a poster with art is visible on Explore", async ({ page }) => {
    const art = "/api/library/art/movie/348?id_type=tmdb&kind=poster";
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64",
    );
    const payload = mockExploreHubPayload();
    payload.rails.recently_added.items[0].poster_url = art;
    await page.route("**/api/library/art/**", async (route) => {
      await route.fulfill({ status: 200, contentType: "image/png", body: png });
    });
    await page.route("**/api/library/feeds/hub**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(payload),
      });
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/explore");
    const section = page.getByTestId("ex-section-new");
    await expect(section).toBeVisible();
    await section.scrollIntoViewIfNeeded();
    await expect.poll(async () =>
      section.evaluate((node, relative) => {
        const img = [...node.querySelectorAll("img")].find((el) => el.getAttribute("src") === relative);
        if (!img || img.naturalWidth <= 0) return "hidden";
        return getComputedStyle(img).opacity;
      }, art),
    ).toBe("1");
  });

  test("Continue Watching shows the picture when the feed has art", async ({ page }) => {
    const art = "/api/library/art/movie/29705?id_type=tmdb&kind=poster";
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64",
    );
    const item = {
      id: 9,
      title: "Example Tunnel Film",
      year: 1935,
      media_type: "movie",
      tmdb_id: 29705,
      rating_key: "29705",
      in_library: true,
      poster_url: art,
      view_offset_ms: 120000,
      duration_ms: 5400000,
      resume_label: "22% watched",
      card_kind: "continue_watching",
    };
    const rail = {
      feed: "continue-watching",
      total: 1,
      note: null,
      items: [item],
    };
    const payload = mockExploreHubPayload({ rails: { continue_watching: rail } });
    await page.route("**/api/library/art/**", async (route) => {
      await route.fulfill({ status: 200, contentType: "image/png", body: png });
    });
    await page.route("**/api/library/feeds/hub**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(payload),
      });
    });
    await page.route("**/api/library/feeds/continue-watching**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(rail),
      });
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/explore");
    const card = page.getByTestId("ex-continue-card-resume").first();
    await expect(card).toBeVisible();
    await card.scrollIntoViewIfNeeded();
    const img = card.locator("img").first();
    await expect(img).toHaveCount(1);
    await expect.poll(async () =>
      img.evaluate((node) => {
        const image = node as HTMLImageElement;
        if (image.naturalWidth <= 0) return "hidden";
        return getComputedStyle(image).opacity;
      }),
    ).toBe("1");
  });

  test("top nav keeps a solid fill on Explore", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/explore");
    await expect(page.getByTestId("ex-section-new")).toBeVisible();
    const nav = page.getByTestId("primary-topbar");
    await expect(nav).toBeVisible();
    const paint = await nav.evaluate((node) => getComputedStyle(node).backgroundColor);
    expect(paint).not.toBe("rgba(0, 0, 0, 0)");
  });

  test("deep-linked facet walls use shared browse controls", async ({ page }) => {
    await page.goto("/explore?genre=Sci-Fi");

    const facet = page.getByTestId("explore-section-facet-filter");
    await expect(facet).toContainText("Genre: Sci-Fi");
    await expect(page.getByTestId("explore-facet-toolbar").getByTestId("media-browse-controls")).toBeVisible();
    await expect(page.getByTestId("explore-facet-wall").getByTestId("explore-facet-title-card")).toContainText("Alien");

    await page.getByTestId("media-browse-controls").getByRole("button", { name: "List" }).click();
    await expect(page).toHaveURL(/genre=Sci-Fi.*view=list|view=list.*genre=Sci-Fi/);

    await page.getByRole("button", { name: "Export CSV" }).click();
    await expect(page.getByRole("button", { name: "Current page · visible columns" })).toBeVisible();
  });

  test("a country list can select titles and open delete", async ({ page }) => {
    await page.goto("/explore?country=Argentina&view=list");
    await expect(page.getByRole("heading", { name: "Country: Argentina" })).toBeVisible();
    await page.getByTestId("explore-facet-select-all").click();
    await expect(page.getByTestId("explore-facet-selection-summary")).toContainText("1 selected");
    await page.getByTestId("explore-facet-manage").click();
    await page.getByTestId("explore-facet-bulk-delete").click();
    await expect(page.getByTestId("bulk-library-delete-dialog")).toBeVisible();
    await expect(page.getByTestId("bulk-library-delete-titles")).toContainText("Alien");
  });
});

const SAMPLE_POSTER =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="450"><rect width="300" height="450" fill="#2b2620"/><rect x="24" y="36" width="252" height="220" rx="8" fill="#463a2a"/></svg>',
  );

const SAMPLE_BACKDROP =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#20252f"/><stop offset="100%" stop-color="#3c2f1f"/></linearGradient></defs><rect width="1280" height="720" fill="url(#g)"/></svg>',
  );

function buildFullHubPayload() {
  return {
    feed: "explore-hub",
    generated_at: 1700000000,
    cached: false,
    curator: {
      name: "The Professor",
      accent: "#E5A00D",
      initial: "T",
    },
    tonight: {
      mode: "curated",
      items: [
        {
          item: {
            id: 301,
            rating_key: "rk-fy-1",
            media_type: "movie",
            title: "Quiet Pier",
            year: 2019,
            genres: ["Drama", "Mystery"],
            runtime_min: 112,
            content_rating: "PG-13",
            vote_average: 8.1,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            why: "Pairs the slow coastal suspense you liked in Harbor Watch with patient character drama.",
            seed_title: "Harbor Watch",
            in_library: true,
          },
          reason: {
            sentence: "Pairs the slow coastal suspense you liked in Harbor Watch with patient character drama.",
            seed_title: "Harbor Watch",
          },
          backdrop_url: SAMPLE_BACKDROP,
          poster_url: SAMPLE_POSTER,
          accent: "#3a2a1c",
        },
        {
          item: {
            id: 302,
            rating_key: "rk-fy-2",
            media_type: "movie",
            title: "Lantern District",
            year: 2021,
            genres: ["Thriller"],
            runtime_min: 104,
            content_rating: "R",
            vote_average: 7.8,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            why: "Same crisp late-night pacing as Amber Meridian, told across a single rainy weekend.",
            seed_title: "Amber Meridian",
            in_library: true,
          },
          reason: {
            sentence: "Same crisp late-night pacing as Amber Meridian, told across a single rainy weekend.",
            seed_title: "Amber Meridian",
          },
          backdrop_url: SAMPLE_BACKDROP,
          poster_url: SAMPLE_POSTER,
          accent: "#3a2a1c",
        },
      ],
    },
    rails: {
      continue_watching: {
        items: [
          {
            id: 101,
            rating_key: "rk-cw-1",
            media_type: "movie",
            title: "Harbor Watch",
            year: 2022,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            progress_pct: 48,
            remaining_min: 52,
            in_library: true,
          },
        ],
      },
      recently_added_episodes: {
        items: [
          {
            id: 102,
            rating_key: "rk-ep-1",
            media_type: "show",
            title: "Northern Signal",
            year: 2024,
            episode_label: "S2 · E4",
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
          {
            id: 202,
            rating_key: "rk-new-s1",
            media_type: "show",
            title: "Night Ferry",
            year: 2023,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            in_library: true,
          },
        ],
      },
      recent_releases: {
        items: [
          {
            id: 203,
            rating_key: "rk-rel-1",
            media_type: "movie",
            title: "Glass Observatory",
            year: 2025,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            in_library: true,
          },
        ],
      },
      for_you: {
        items: [
          {
            id: 301,
            rating_key: "rk-fy-1",
            media_type: "movie",
            title: "Quiet Pier",
            year: 2019,
            genres: ["Drama", "Mystery"],
            runtime_min: 112,
            content_rating: "PG-13",
            vote_average: 8.1,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            why: "Pairs the slow coastal suspense you liked in Harbor Watch with patient character drama.",
            seed_title: "Harbor Watch",
            in_library: true,
          },
          {
            id: 302,
            rating_key: "rk-fy-2",
            media_type: "movie",
            title: "Lantern District",
            year: 2021,
            genres: ["Thriller"],
            runtime_min: 104,
            content_rating: "R",
            vote_average: 7.8,
            poster_url: SAMPLE_POSTER,
            backdrop_url: SAMPLE_BACKDROP,
            why: "Same crisp late-night pacing as Amber Meridian, told across a single rainy weekend.",
            seed_title: "Amber Meridian",
            in_library: true,
          },
        ],
      },
      seasonal_spotlight: {
        items: [
          {
            id: 401,
            rating_key: "rk-sea-1",
            media_type: "movie",
            title: "Winter Harbor",
            year: 1998,
            poster_url: SAMPLE_POSTER,
            in_library: true,
            shelf_role: "Classic",
            curator_note: "A harbour town snowed in for a week, told with real warmth.",
          },
        ],
        meta: {
          label: "Winter",
          theme: "Quiet snowbound stories for long evenings indoors.",
          until: "Jan 10",
        },
      },
      revisit_these: {
        items: [
          {
            id: 501,
            rating_key: "rk-rev-1",
            media_type: "movie",
            title: "Cedar Road",
            year: 2014,
            poster_url: SAMPLE_POSTER,
            why: "You rated it five stars — it has been a few seasons since the last watch.",
            in_library: true,
          },
        ],
      },
      on_this_day: {
        items: [
          {
            id: 502,
            rating_key: "rk-otd-1",
            media_type: "movie",
            title: "Autumn Dispatch",
            year: 2001,
            poster_url: SAMPLE_POSTER,
            anniversary_context: "Premiered on this date twenty-five years ago.",
            in_library: true,
          },
        ],
      },
      afterglow: {
        items: [
          {
            id: 503,
            rating_key: "rk-ag-1",
            media_type: "movie",
            title: "Silver Compass",
            year: 2017,
            poster_url: SAMPLE_POSTER,
            why: "Matches the quiet maritime mood of your recent watches.",
            in_library: true,
          },
        ],
      },
      unfinished: {
        items: [
          {
            id: 601,
            rating_key: "rk-unf-1",
            media_type: "movie",
            title: "Paper Telegraph",
            year: 2016,
            poster_url: SAMPLE_POSTER,
            in_library: true,
          },
        ],
      },
    },
    overview: {},
    health: {},
  };
}

interface ExploreMockOptions {
  llmConfigured?: boolean;
  role?: "owner" | "member";
  liveEnabled?: boolean;
  hubPayload?: Record<string, any>;
}

async function setupExploreMocks(page: Page, opts: ExploreMockOptions = {}) {
  const {
    llmConfigured = true,
    role = "owner",
    liveEnabled = true,
    hubPayload = buildFullHubPayload(),
  } = opts;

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
          id: "member-42",
          display_name: role === "owner" ? "Owner Member" : "Household Member",
          role,
          auto_confirm_adds: true,
        },
        features: {
          llm_configured: llmConfigured,
          live_channels_enabled: liveEnabled,
          live_channels_ready: liveEnabled,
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
          llm_configured: llmConfigured,
          live_channels_enabled: liveEnabled,
          live_channels_ready: liveEnabled,
        },
        user: {
          id: "member-42",
          display_name: role === "owner" ? "Owner Member" : "Household Member",
          role,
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
      body: JSON.stringify(hubPayload),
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
        items: hubPayload?.rails?.recently_added_episodes?.items || [],
      }),
    });
  });

  await page.route("**/api/live-channels/on-now*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        liveEnabled
          ? {
              enabled: true,
              ready: true,
              channels: [
                {
                  id: "ch-1",
                  name: "Cinema One",
                  now: { title: "Midnight Train", percent: 42, seconds_remaining: 2280 },
                  poster_url: SAMPLE_BACKDROP,
                },
                {
                  id: "ch-2",
                  name: "Noir Classics",
                  now: { title: "Rain on Fifth", percent: 65, seconds_remaining: 1320 },
                  poster_url: SAMPLE_BACKDROP,
                },
              ],
            }
          : { enabled: false, ready: false, channels: [] },
      ),
    });
  });
}

test.describe("Explore sections and interactions", () => {
  test("renders all 8 sections in spec order, cycles hero without height jump, persists collection tab, and passes axe in dark & Lights Up", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: true });
    await page.goto("/explore");

    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    await expect(page.getByTestId("ex-eyebrow")).toContainText("Tonight ·");

    // Verify exact vertical section order:
    // Hero -> Continue watching -> New in the collection -> For you -> On Live now -> Seasonal -> Rediscover -> Unfinished
    const sectionOrder = [
      "ex-hero",
      "ex-section-continue",
      "ex-section-new",
      "ex-section-for-you",
      "ex-section-live",
      "ex-section-seasonal",
      "ex-section-rediscover",
      "ex-section-unfinished",
    ];
    let prevTop = -1;
    for (const id of sectionOrder) {
      const box = await page.getByTestId(id).boundingBox();
      expect(box, `Expected ${id} to be visible`).not.toBeNull();
      expect(box!.y).toBeGreaterThan(prevTop);
      prevTop = box!.y;
    }

    // Continue watching shows both resume progress and New episode badge
    await expect(page.getByTestId("ex-section-continue")).toContainText("Harbor Watch");
    await expect(page.getByTestId("ex-section-continue")).toContainText("New episode");

    // Hero shows first pick & the Tonight strip jumps without changing hero height
    const hero = page.getByTestId("ex-hero");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    const heightBefore = (await hero.boundingBox())!.height;
    await page.getByTestId("ex-hero-thumb-1").click();
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Lantern District");
    await expect(page.getByTestId("ex-hero-live")).toContainText("Lantern District");
    const heightAfter = (await hero.boundingBox())!.height;
    expect(Math.round(heightAfter)).toBe(Math.round(heightBefore));

    // New in the collection toggle switches tabs and persists across reload
    await page.getByTestId("ex-new-tab-movie").click();
    await expect(page.getByTestId("ex-new-track")).toContainText("Amber Meridian");
    await expect(page.getByTestId("ex-new-track")).not.toContainText("Night Ferry");
    await page.reload();
    await expect(page.getByTestId("ex-new-tab-movie")).toHaveAttribute("aria-selected", "true");

    // Zero horizontal overflow at desktop
    const overflowDesktop = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflowDesktop).toBe(false);

    // Axe check in dark mode
    const darkAxe = await new AxeBuilder({ page })
      .include('[data-testid="ex-new-root"]')
      .disableRules(["page-has-heading-one"])
      .analyze();
    const darkSerious = darkAxe.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(darkSerious, JSON.stringify(darkSerious, null, 2)).toEqual([]);

    // Axe check in Lights Up mode
    await page.evaluate(() => {
      document.documentElement.dataset.theme = "lights-up";
    });
    const lightAxe = await new AxeBuilder({ page })
      .include('[data-testid="ex-new-root"]')
      .disableRules(["page-has-heading-one"])
      .analyze();
    const lightSerious = lightAxe.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(lightSerious, JSON.stringify(lightSerious, null, 2)).toEqual([]);
  });

  test("hides every empty section with zero empty-state sentences, and shows owner-only no-LLM link", async ({
    page,
  }) => {
    const partialPayload = {
      feed: "explore-hub",
      generated_at: 1700000000,
      cached: false,
      curator: { name: "The Professor", accent: "#E5A00D", initial: "T" },
      rails: {
        continue_watching: { items: [] },
        recently_added_episodes: { items: [] },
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
    };

    // Owner sees one-line link when LLM is unconfigured
    await setupExploreMocks(page, {
      llmConfigured: false,
      role: "owner",
      liveEnabled: false,
      hubPayload: partialPayload,
    });
    await page.goto("/explore");
    await expect(page.getByTestId("ex-owner-llm-notice")).toBeVisible();
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Amber Meridian");
    await expect(page.getByTestId("ex-section-continue")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-for-you")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-live")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-seasonal")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-rediscover")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-unfinished")).toHaveCount(0);

    // Non-owner member never sees the owner LLM link
    await setupExploreMocks(page, {
      llmConfigured: false,
      role: "member",
      liveEnabled: false,
      hubPayload: partialPayload,
    });
    await page.reload();
    await expect(page.getByTestId("ex-owner-llm-notice")).toHaveCount(0);
  });

  test("first-run empty library shows clean hero prompt and phone layout has zero horizontal overflow", async ({
    page,
  }) => {
    const emptyPayload = {
      feed: "explore-hub",
      generated_at: 1700000000,
      cached: false,
      curator: { name: "The Professor", accent: "#E5A00D", initial: "T" },
      rails: {
        continue_watching: { items: [] },
        recently_added_episodes: { items: [] },
        recently_added: { items: [] },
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
    };

    await page.setViewportSize({ width: 390, height: 844 });
    await setupExploreMocks(page, {
      llmConfigured: true,
      liveEnabled: false,
      hubPayload: emptyPayload,
    });
    await page.goto("/explore");
    await expect(page.getByTestId("ex-hero-first-run")).toBeVisible();
    await expect(page.getByTestId("ex-hero-first-run")).toContainText("Start here");
    await expect(page.getByTestId("ex-section-continue")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-new")).toHaveCount(0);
    await expect(page.getByTestId("ex-section-for-you")).toHaveCount(0);

    const overflowPhone = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflowPhone).toBe(false);
  });

  test("phone layout with full sections passes axe and has zero horizontal overflow", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: true });
    await page.goto("/explore");
    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    // Only 1 live card visible on phone
    await expect(page.getByTestId("ex-live-card-0")).toBeVisible();
    await expect(page.getByTestId("ex-live-card-1")).toBeHidden();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);

    const axe = await new AxeBuilder({ page })
      .include('[data-testid="ex-new-root"]')
      .disableRules(["page-has-heading-one"])
      .analyze();
    const serious = axe.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(serious, JSON.stringify(serious, null, 2)).toEqual([]);
  });

  test("every Browse and See all link opens a real page", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: true });
    // The "See all" pages load the rail's own feed.
    await page.route(
      /\/api\/library\/feeds\/(recently-added|recent-releases|continue-watching|for-you|unfinished|revisit-these|on-this-day|afterglow)/,
      async (route) => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ items: [], total: 0 }),
        });
      },
    );
    await page.goto("/explore");
    await expect(page.getByTestId("ex-new-root")).toBeVisible();

    const hrefs = await page
      .locator(".ex-browse-link, .ex-see-all, .ex-rediscover-all")
      .evaluateAll((links) => links.map((link) => link.getAttribute("href") || ""));
    expect(hrefs.length).toBeGreaterThanOrEqual(6);

    for (const href of [...new Set(hrefs)]) {
      await page.goto(href);
      await expect(page.getByTestId("not-found-page"), href).toHaveCount(0);
      if (href.startsWith("/explore/section/")) {
        await expect(page.getByTestId("explore-section-title"), href).toBeVisible();
      }
    }
  });

  test("each seasonal pick explains why it's on the shelf", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: true });
    await page.goto("/explore");
    const band = page.getByTestId("ex-section-seasonal");
    await expect(band).toBeVisible();
    const why = band.getByTestId("ex-seasonal-why");
    await expect(why).toBeHidden();

    await band.getByTestId("ex-seasonal-why-btn").hover();
    await expect(why).toBeVisible();
    await expect(why).toContainText("Classic");
    await expect(why).toContainText("snowed in for a week");

    // The floating window opens next to and on top of the poster rail, large enough to
    // show all text without internal scrolling or clipping.
    const posterBox = (await band.locator(".ex-poster-120").first().boundingBox())!;
    const whyBox = (await why.boundingBox())!;
    expect(whyBox.width).toBeGreaterThan(posterBox.width);
    expect(whyBox.x).toBeGreaterThanOrEqual(0);
    expect(whyBox.y).toBeGreaterThanOrEqual(0);
    expect(whyBox.x + whyBox.width).toBeLessThanOrEqual(1440);
    expect(whyBox.y + whyBox.height).toBeLessThanOrEqual(900);
    const fitsWithoutScroll = await why.evaluate(
      (el) => el.scrollHeight <= el.clientHeight + 1 && el.scrollWidth <= el.clientWidth + 1,
    );
    expect(fitsWithoutScroll).toBe(true);

    await page.mouse.move(0, 0);
    await expect(why).toBeHidden();
    const btn = band.getByTestId("ex-seasonal-why-btn");
    await btn.click();
    await page.mouse.move(0, 0);
    await expect(btn).toHaveAttribute("aria-expanded", "true");
    await expect(why).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(why).toBeHidden();
  });

  test("TV in New in the collection loads its own titles, more as it scrolls", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: true });
    const shows = Array.from({ length: 30 }, (_, i) => ({
      id: 900 + i,
      rating_key: `rk-show-${i}`,
      media_type: "show",
      title: `Placeholder Show ${i + 1}`,
      year: 2000 + (i % 20),
      poster_url: SAMPLE_POSTER,
      in_library: true,
    }));
    const requested: string[] = [];
    await page.route(/\/api\/library\/feeds\/recently-added\?/, async (route) => {
      const url = new URL(route.request().url());
      if (url.searchParams.get("media_type") !== "show") {
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [], total: 0 }) });
        return;
      }
      const offset = Number(url.searchParams.get("offset") || 0);
      const limit = Number(url.searchParams.get("limit") || 12);
      requested.push(`${offset}`);
      const items = shows.slice(offset, offset + limit);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, total: shows.length, offset, limit, has_more: offset + items.length < shows.length }),
      });
    });
    await page.goto("/explore");
    await page.getByTestId("ex-new-tab-show").click();
    const track = page.getByTestId("ex-new-track");
    await expect(track.getByText("Placeholder Show 20", { exact: true })).toHaveCount(1);
    await track.evaluate((node) => node.scrollTo({ left: node.scrollWidth }));
    await expect(track.getByText("Placeholder Show 30", { exact: true })).toHaveCount(1);
    expect(requested.slice(0, 2)).toEqual(["0", "20"]);
  });

  test("iPad touch: single tap on Continue watching Play opens playback immediately", async ({
    browser,
  }) => {
    const context = await browser.newContext({
      viewport: { width: 820, height: 1180 },
      hasTouch: true,
      isMobile: true,
    });
    const page = await context.newPage();
    try {
      await setupExploreMocks(page, { llmConfigured: true, liveEnabled: false });
      await page.route("**/api/library/watch/rk-cw-1**", async (route) => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            rating_key: "rk-cw-1",
            title: "Harbor Watch",
            media_type: "movie",
            stream_url: "/api/library/watch/rk-cw-1/stream",
          }),
        });
      });

      await page.goto("/explore");
      const continueSection = page.getByTestId("ex-section-continue");
      await expect(continueSection).toBeVisible();

      // Hover-only desktop rail arrows are hidden on touch iPad viewports so tapping
      // inside the rail never triggers Safari's first-tap-as-hover heuristic.
      const prevArrow = continueSection.locator(".ex-rail-arrow-prev");
      await expect(prevArrow).toBeHidden();

      const playLink = continueSection.getByTestId("ex-continue-play").first();
      await expect(playLink).toBeVisible();
      const box = await playLink.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.width).toBeGreaterThanOrEqual(44);
      expect(box!.height).toBeGreaterThanOrEqual(44);

      // Single tap starts playback immediately (no double-tap required).
      await playLink.tap();
      await expect(page).toHaveURL(/\/watch\/rk-cw-1/);
    } finally {
      await context.close();
    }
  });

  for (const size of [
    { width: 1440, height: 900 },
    { width: 1024, height: 1100 },
    { width: 390, height: 844 },
  ]) {
    test(`Lights Up shows the main pick's artwork beside readable words at ${size.width} px`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.addInitScript(() => window.localStorage.setItem("projectionist.ui_theme", "lights-up"));
      await setupExploreMocks(page, { llmConfigured: true, liveEnabled: true });
      await page.route("**/hero-black.png", (route) => route.fulfill({ contentType: "image/png", body: plainPng(0) }));
      await page.goto("/explore");
      await page.evaluate(() => (document.documentElement.dataset.theme = "lights-up"));
      await page.locator(".ex-hero-backdrop").evaluate((img: HTMLImageElement) => (img.src = "/hero-black.png"));
      await expectHeroArtwork(page, "[data-testid=ex-hero]", size.width < 700 ? { x: 0.7, y: 0.15 } : { x: 0.97, y: 0.5 });
    });
  }

  test("Pick for me puts one title on the hero", async ({ page }) => {
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: false });
    await page.route("**/api/library/quick-pick**", async (route) => {
      const url = new URL(route.request().url());
      expect(url.searchParams.get("max_runtime")).toBe("90");
      expect(url.searchParams.get("mood")).toBe("laugh");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          item: {
            title: "Sample Feature",
            year: 1999,
            media_type: "movie",
            tmdb_id: 11,
            in_library: true,
            rating_key: "rk-pick",
          },
          why: "A short one for tonight.",
        }),
      });
    });
    await page.goto("/explore");
    await expect(page.getByTestId("ex-pick-for-me")).toBeVisible();
    await page.getByTestId("ex-pick-runtime-under-90").click();
    await page.getByTestId("ex-pick-mood-light").click();
    await page.getByTestId("ex-pick-go").click();
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Sample Feature");
    await expect(page.getByTestId("ex-hero")).toContainText("A short one for tonight.");
  });

  test("card menu saves More like this", async ({ page }) => {
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: false });
    let saved: Record<string, unknown> | null = null;
    await page.route("**/api/preferences", async (route) => {
      saved = (route.request().postDataJSON() || {}) as Record<string, unknown>;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
    });
    await page.goto("/explore");
    await page.getByTestId("ex-new-tab-movie").click();
    await page.getByRole("button", { name: "Actions for Amber Meridian" }).click();
    await page.getByTestId("poster-action-more-like").click();
    await expect(page.getByTestId("poster-action-flash")).toContainText("more like this");
    expect(saved?.signal_type).toBe("positive");
    expect(saved?.text).toBe("Amber Meridian");
  });

  test("the card menu sits on the poster, not on the words under it", async ({ page }) => {
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: false });
    await page.goto("/explore");
    const card = page.locator('[data-testid="ex-section-new"] .ex-poster-card').first();
    await card.scrollIntoViewIfNeeded();
    const poster = await card.locator(".ex-poster-140").boundingBox();
    const button = await card.getByRole("button", { name: /^Actions for/ }).boundingBox();
    expect(poster && button).toBeTruthy();
    expect(button!.y + button!.height).toBeLessThanOrEqual(poster!.y + poster!.height);
    expect(button!.y).toBeGreaterThan(poster!.y);
  });

  test("Not for me hides the card from Explore", async ({ page }) => {
    await setupExploreMocks(page, { llmConfigured: true, liveEnabled: false });
    await page.route("**/api/preferences", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
    });
    await page.goto("/explore");
    await page.getByTestId("ex-new-tab-movie").click();
    await expect(page.getByTestId("ex-new-track")).toContainText("Amber Meridian");
    await page.getByRole("button", { name: "Actions for Amber Meridian" }).click();
    await page.getByTestId("poster-action-not-for-me").click();
    await expect(page.getByTestId("poster-action-flash")).toContainText("leave this one off Explore");
    await expect(page.getByTestId("ex-section-new")).not.toContainText("Amber Meridian");
  });
});
