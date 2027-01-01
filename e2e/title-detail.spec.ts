import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { expectHeroArtwork, plainPng } from "./fixtures/hero-artwork";

const FULL_MOVIE = {
  media_type: "movie",
  title: "Harbor Watch",
  year: 2022,
  tmdb_id: 90101,
  rating_key: "rk-90101",
  plex_rating_key: "rk-90101",
  plex_machine_id: "srv-demo",
  in_library: true,
  poster_url: "",
  backdrop_url: "",
  overview:
    "A coastal hydrographer discovers an unlogged shipping beacon broadcasting outdated tide charts across a fogbound strait, drawing two estranged siblings into a quiet reckoning over what was abandoned on the shoals.",
  genres: ["Mystery", "Drama"],
  runtime_minutes: 128,
  content_rating: "PG-13",
  rating: 8.1,
  release_date: "2022-10-14",
  original_language: "en",
  countries: ["Canada"],
  collection_name: "Harbor Trilogy",
  file_size_bytes: 14_200_000_000,
  trailer_youtube_key: "dQw4w9WgXcQ",
  view_count: 1,
  last_viewed_at: 1730000000,
  user_stars: 0,
  directors: ["Elena Vance"],
  cast: ["Samira Cole", "David Park", "Nadia Lin"],
  credits: [
    {
      name: "Elena Vance",
      department: "Directing",
      job: "Director",
      tmdb_person_id: 501,
    },
    {
      name: "Samira Cole",
      department: "Acting",
      character: "Mara",
      tmdb_person_id: 502,
    },
    {
      name: "David Park",
      department: "Acting",
      character: "Toby",
      tmdb_person_id: 503,
    },
    {
      name: "Nadia Lin",
      department: "Acting",
      character: "Hollis",
      tmdb_person_id: 504,
    },
    {
      name: "Owen Brooks",
      department: "Acting",
      character: "Caleb",
      tmdb_person_id: 505,
    },
    {
      name: "Priya Nair",
      department: "Acting",
      character: "Dr. Rao",
      tmdb_person_id: 506,
    },
    {
      name: "Liam Mercer",
      department: "Acting",
      character: "Kenji",
      tmdb_person_id: 507,
    },
    {
      name: "Tessa Ward",
      department: "Acting",
      character: "June",
      tmdb_person_id: 508,
    },
  ],
  keywords: ["lighthouse", "maritime", "fog"],
  plot_knowledge: {
    motifs: ["Tide charts", "Shortwave radio"],
    themes: ["Estrangement", "Memory"],
    has_overview: true,
  },
  curator: { name: "Clara", accent: "#d97706", initial: "C" },
  reason: {
    sentence:
      "You watched Salt Fog; Harbor Watch — Elena Vance is behind both.",
    seed_title: "Salt Fog",
    kind: "watched_bridge",
  },
  resume: {
    plex_rating_key: "rk-90101",
    offset_ms: 3_146_000,
    total_ms: 7_680_000,
    remaining_ms: 3_734_000,
    progress_pct: 41,
  },
  on_list: false,
  watchlist_pin_id: null,
  playability: { is_4k: true, is_hdr: true, resolution: "4K", hdr: "HDR10" },
};

const MINIMAL_MOVIE = {
  media_type: "movie",
  title: "Quiet Pier",
  year: 2019,
  tmdb_id: 90102,
  rating_key: "rk-90102",
  plex_rating_key: "rk-90102",
  in_library: true,
  poster_url: "",
  backdrop_url: "",
  overview: "A quiet afternoon along a timber pier.",
  genres: ["Drama"],
  runtime_minutes: 92,
  file_size_bytes: 8_400_000_000,
  trailer_youtube_key: "",
  collection_name: "",
  curator: { name: "Clara", accent: "#d97706", initial: "C" },
  reason: null,
  resume: null,
  on_list: false,
  watchlist_pin_id: null,
  playability: null,
};

const TV_SHOW = {
  media_type: "show",
  title: "Signal Tower",
  year: 2021,
  tmdb_id: 90201,
  rating_key: "rk-90201",
  plex_rating_key: "rk-90201",
  library_item_id: 42,
  in_library: true,
  poster_url: "",
  backdrop_url: "",
  overview:
    "Operators at a remote relay station decode an intermittent broadcast.",
  genres: ["Sci-Fi", "Thriller"],
  content_rating: "TV-14",
  rating: 8.4,
  first_air_date: "2021-04-08",
  status: "Returning Series",
  original_language: "en",
  credits: [
    {
      name: "Maren Solberg",
      job: "Creator",
      department: "Directing",
      tmdb_person_id: 601,
    },
  ],
  curator: { name: "Clara", accent: "#d97706", initial: "C" },
  reason: null,
  resume: {
    plex_rating_key: "rk-ep-205",
    offset_ms: 2_400_000,
    total_ms: 3_480_000,
    remaining_ms: 1_080_000,
    progress_pct: 69,
    season_number: 2,
    episode_number: 5,
    episode_code: "S2E5",
    episode_title: "Low Tide",
  },
  on_list: true,
  watchlist_pin_id: "pin-90201",
  playability: null,
};

const NOT_IN_LIBRARY = {
  media_type: "movie",
  title: "Lantern Bay",
  year: 2025,
  tmdb_id: 90301,
  in_library: false,
  poster_url: "",
  backdrop_url: "",
  overview: "A cartographer maps disappearing islands off a northern coast.",
  genres: ["Adventure", "Mystery"],
  runtime_minutes: 114,
  rating: 7.8,
  curator: { name: "Clara", accent: "#d97706", initial: "C" },
  reason: {
    sentence:
      "You watched Harbor Watch; Lantern Bay — coastal mystery and estranged guides.",
    seed_title: "Harbor Watch",
    kind: "watched_bridge",
  },
  resume: null,
  on_list: false,
  watchlist_pin_id: null,
  playability: null,
};

const SHOW_SEASONS = {
  show_id: 42,
  show_title: "Signal Tower",
  total_seasons: 5,
  total_episodes: 10,
  seasons: [
    {
      season_number: 1,
      episode_count: 2,
      watched_count: 2,
      episodes: [
        {
          id: 1,
          rating_key: "rk-ep-101",
          season_number: 1,
          episode_number: 1,
          title: "First Light",
          summary: "The relay wakes after ten silent winters.",
          runtime_minutes: 56,
          view_count: 1,
          unwatched: false,
        },
        {
          id: 2,
          rating_key: "rk-ep-102",
          season_number: 1,
          episode_number: 2,
          title: "Carrier Wave",
          summary: "A second beacon answers from the north.",
          runtime_minutes: 54,
          view_count: 1,
          unwatched: false,
        },
      ],
    },
    {
      season_number: 2,
      episode_count: 2,
      watched_count: 1,
      episodes: [
        {
          id: 3,
          rating_key: "rk-ep-204",
          season_number: 2,
          episode_number: 4,
          title: "Drift",
          summary: "Storm fronts scatter the signal.",
          runtime_minutes: 58,
          view_count: 1,
          unwatched: false,
        },
        {
          id: 4,
          rating_key: "rk-ep-205",
          season_number: 2,
          episode_number: 5,
          title: "Low Tide",
          summary: "The team crosses the causeway at dusk.",
          runtime_minutes: 58,
          view_count: 0,
          unwatched: true,
        },
      ],
    },
    {
      season_number: 3,
      episode_count: 1,
      watched_count: 0,
      episodes: [
        {
          id: 5,
          rating_key: "rk-ep-301",
          season_number: 3,
          episode_number: 1,
          title: "Open Water",
          summary: "A new crew arrives for the spring rotation.",
          runtime_minutes: 55,
          view_count: 0,
          unwatched: true,
        },
      ],
    },
  ],
};

const RELATIONS_FULL = {
  items: [
    {
      relation: "neighbor",
      why: { label: "Shared motif", detail: "coastal beacons" },
      peer: {
        media_type: "movie",
        tmdb_id: 91001,
        rating_key: "rk-91001",
        title: "Salt Fog",
        year: 2020,
        poster_url: "",
      },
    },
    {
      relation: "directed_by",
      peer: {
        media_type: "movie",
        tmdb_id: 91002,
        rating_key: "rk-91002",
        title: "Breakwater",
        year: 2018,
        poster_url: "",
      },
    },
    {
      relation: "collection",
      peer: {
        media_type: "movie",
        tmdb_id: 91003,
        rating_key: "rk-91003",
        title: "Harbor Watch II",
        year: 2024,
        poster_url: "",
      },
    },
  ],
};

async function stubTitleApis(
  page: Page,
  {
    detailPayload = FULL_MOVIE as Record<string, any>,
    relations = RELATIONS_FULL,
    theme = "dark",
  }: {
    detailPayload?: Record<string, any>;
    relations?: Record<string, any>;
    theme?: "dark" | "light";
  } = {},
) {
  await page.addInitScript(
    (t) => {
      window.localStorage.setItem("projectionist.ui_theme", t);
      document.documentElement.dataset.theme = t;
    },
    theme === "light" ? "lights-up" : "lights-down",
  );

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: true,
          seerr_enabled: true,
          plex_enabled: true,
          llm_configured: true,
        },
        user: {
          id: "u-owner",
          display_name: "Alex",
          role: "owner",
          auto_confirm_adds: true,
        },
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
        user: {
          id: "u-owner",
          display_name: "Alex",
          role: "owner",
          auto_confirm_adds: true,
        },
      }),
    }),
  );

  await page.route("**/api/title/*/*/relations*", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(relations),
    }),
  );

  await page.route("**/api/title/*/*", (route) => {
    const url = route.request().url();
    if (url.includes("/relations") || url.includes("/subtitles")) {
      return route.continue();
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(detailPayload),
    });
  });

  await page.route("**/api/library/tv/seasons*", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(SHOW_SEASONS),
    }),
  );

  await page.route("**/api/watchlist**", (route) => {
    const method = route.request().method();
    if (method === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "pin-created-1",
          title: detailPayload.title,
        }),
      });
    }
    if (method === "DELETE") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ removed: true }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], count: 0 }),
    });
  });

  await page.route("**/api/reviews*", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: true, stars: 4 }),
    }),
  );

  await page.route("**/api/preferences", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ saved: true }),
    }),
  );

  await page.route("**/api/recommendations/inbox*", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], unread_count: 0 }),
    }),
  );
}

test.describe("Title detail", () => {
  test("full movie renders hero without year, resume button, curator card, My list toggle, rating, More menu keyboard nav, and 3 rails", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 960 });
    await stubTitleApis(page, { detailPayload: FULL_MOVIE });
    await page.goto("/title/movie/90101");

    await expect(page.getByTestId("td-new-root")).toBeVisible();
    await expect(page.getByTestId("td-title")).toHaveText("Harbor Watch");
    await expect(page.getByTestId("td-facts")).toContainText("2022");
    await expect(page.getByTestId("td-facts")).toContainText("★ 8.1");
    await expect(page.getByTestId("td-badge-4k")).toHaveText("4K");
    await expect(page.getByTestId("td-badge-hdr")).toHaveText("HDR10");

    // Resume button replaces Play (only one primary action)
    await expect(page.getByTestId("td-resume-btn")).toContainText(
      "Resume · 1:02:14 left",
    );
    await expect(page.getByTestId("td-play-btn")).toHaveCount(0);

    // Curator card with highlighted seed title and Chat link
    const curatorCard = page.getByTestId("td-curator-card");
    await expect(curatorCard).toBeVisible();
    await expect(curatorCard).toContainText("Clara");
    await expect(curatorCard).toContainText("Salt Fog");
    await expect(page.getByTestId("td-curator-card-ask")).toHaveAttribute(
      "href",
      /\/chat\?prefill=/,
    );
    await expect(page.getByTestId("td-curator-card-ask")).toContainText("Tell me more");
    await expect(page.getByTestId("td-more-like-btn")).toBeVisible();
    await expect(page.getByTestId("td-not-for-me-btn")).toBeVisible();

    // My list toggles cleanly
    const myListBtn = page.getByTestId("td-mylist-btn");
    await expect(myListBtn).toHaveAccessibleName("Add to My list");
    await myListBtn.click();
    await expect(myListBtn).toHaveAccessibleName("On My list");
    await myListBtn.click();
    await expect(myListBtn).toHaveAccessibleName("Add to My list");

    // Rating square saves
    await page.getByTestId("td-rate-4").click();
    await expect(page.getByTestId("td-rating-picker")).toContainText("4/5");

    // More menu opens with Start over, arrow nav, and Escape returns focus
    const moreBtn = page.getByTestId("td-more-btn");
    await moreBtn.click();
    await expect(page.getByTestId("td-more-menu")).toBeVisible();
    await expect(page.getByTestId("td-more-start-over")).toBeVisible();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("td-more-menu")).toHaveCount(0);
    await expect(moreBtn).toBeFocused();

    // All three rails render
    await expect(page.getByTestId("td-rail-more-like")).toBeVisible();
    await expect(page.getByTestId("td-rail-crew")).toBeVisible();
    await expect(page.getByTestId("td-rail-collection")).toBeVisible();

    // Phone viewport keeps Trailer icon button visible per board
    await page.setViewportSize({ width: 390, height: 844 });
    const trailer = page.getByTestId("td-trailer-btn");
    await expect(trailer).toBeVisible();
    await expect(trailer).toHaveAttribute(
      "href",
      "https://www.themoviedb.org/movie/90101/videos?active_nav_item=Trailers",
    );
    await expect(trailer).toHaveAttribute("target", "_blank");
    await expect(trailer).toHaveCSS("text-decoration-line", "none");
  });

  test("minimal movie hides curator card, 4K/HDR badges, and empty rails", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await stubTitleApis(page, {
      detailPayload: MINIMAL_MOVIE,
      relations: { items: [] },
    });
    await page.goto("/title/movie/90102");

    await expect(page.getByTestId("td-title")).toHaveText("Quiet Pier");
    await expect(page.getByTestId("td-play-btn")).toBeVisible();
    await expect(page.getByTestId("td-curator-card")).toHaveCount(0);
    await expect(page.getByTestId("td-badge-4k")).toHaveCount(0);
    await expect(page.getByTestId("td-badge-hdr")).toHaveCount(0);
    await expect(page.getByTestId("td-detail-library")).toContainText(
      "8.40 GB",
    );
    await expect(page.getByTestId("td-rails")).toHaveCount(0);
  });

  test("TV show opens on active season tab with keyboard tablist nav and episode list", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 960 });
    await stubTitleApis(page, {
      detailPayload: TV_SHOW,
      relations: { items: [] },
    });
    await page.goto("/title/show/90201");

    await expect(page.getByTestId("td-title")).toHaveText("Signal Tower");
    await expect(page.getByTestId("td-resume-btn")).toContainText(
      "Resume S2 E5 · 18 min left",
    );
    await expect(page.getByTestId("td-on-season")).toContainText(
      "You're on season 2",
    );
    await expect(page.getByTestId("td-up-next")).toContainText("S2 E5 · Low Tide");
    await expect(page.getByTestId("td-season-new-2")).toContainText("1 new");
    await expect(page.getByTestId("td-season-new-3")).toContainText("1 new");
    // Watched button is not on TV shows
    await expect(page.getByTestId("td-watched-btn")).toHaveCount(0);

    // Season 2 tab is selected initially
    const s2Tab = page.getByTestId("td-season-tab-2");
    await expect(s2Tab).toHaveAttribute("aria-selected", "true");
    await expect(page.getByTestId("td-episode-2-5")).toContainText("Low Tide");

    // Keyboard ArrowRight switches to Season 3
    await s2Tab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("td-season-tab-3")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(page.getByTestId("td-episode-3-1")).toContainText(
      "Open Water",
    );
  });

  test("TV show with watched progress and no resume payload plays next unwatched, renders episode stills, and rounds runtime half-up", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 960 });
    await stubTitleApis(page, {
      detailPayload: { ...TV_SHOW, resume: null },
      relations: { items: [] },
    });
    // Minimal valid 1x1 PNG data URI served as episode still
    const tinyPng =
      "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
    await page.route("**/api/library/tv/seasons*", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...SHOW_SEASONS,
          seasons: SHOW_SEASONS.seasons.map((season) => ({
            ...season,
            episodes: season.episodes.map((ep) => ({
              ...ep,
              still_url: tinyPng,
              duration_ms: ep.episode_number === 5 ? 2_675_000 : 3_480_000,
              runtime_minutes: ep.episode_number === 5 ? 44 : ep.runtime_minutes,
            })),
          })),
        }),
      }),
    );

    await page.goto("/title/show/90201");
    await expect(page.getByTestId("td-resume-btn")).toContainText("Play S2 E5");
    await expect(page.getByTestId("td-season-tab-2")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const epRow = page.getByTestId("td-episode-2-5");
    await expect(epRow.locator(".td-episode-still img")).toBeVisible();
    await expect(epRow).toContainText("45 min");
  });

  test("a show's page wakes the episode its Play button opens, after the seasons arrive", async ({ page }) => {
    await stubTitleApis(page, {
      detailPayload: { ...TV_SHOW, resume: null },
      relations: { items: [] },
    });
    const asked: string[] = [];
    await page.route("**/api/playback/prepare", async (route) => {
      asked.push(route.request().postDataJSON().rating_key);
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    });
    // Slower than the page waits before it asks: it must not settle on the show itself.
    await page.route("**/api/library/tv/seasons*", async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 1_200));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(SHOW_SEASONS) });
    });
    await page.goto("/title/show/90201");
    const play = page.getByTestId("td-resume-btn");
    await expect(play).toContainText("Play S2 E5");
    const opens = String(await play.getAttribute("href")).split("/watch/")[1].split("?")[0];
    await expect.poll(() => asked).toEqual([opens]);
  });

  test("?season=N (the Episode breadcrumb) opens that season's tab", async ({
    page,
  }) => {
    await stubTitleApis(page, {
      detailPayload: TV_SHOW,
      relations: { items: [] },
    });
    await page.goto("/title/show/90201?season=3");
    await expect(page.getByTestId("td-season-tab-3")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await page.goto("/title/show/90201?season=9");
    // Unknown season: falls back to the resume season.
    await expect(page.getByTestId("td-season-tab-2")).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  test("not-in-library title shows Request CTA and keeps curator card", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await stubTitleApis(page, {
      detailPayload: NOT_IN_LIBRARY,
      relations: { items: [] },
    });
    await page.goto("/title/movie/90301");

    await expect(page.getByTestId("td-title")).toHaveText("Lantern Bay");
    await expect(page.getByTestId("td-request-btn")).toBeVisible();
    await expect(page.getByTestId("td-play-btn")).toHaveCount(0);
    await expect(page.getByTestId("td-curator-card")).toBeVisible();
  });

  test("passes WCAG 2.1 AA axe audits on movie (dark/light/phone), TV show, and not-in-library", async ({
    page,
  }) => {
    const cases: Array<{
      name: string;
      url: string;
      payload: Record<string, any>;
      width: number;
      height: number;
      theme: "dark" | "light";
    }> = [
      {
        name: "movie-dark-1440",
        url: "/title/movie/90101",
        payload: FULL_MOVIE,
        width: 1440,
        height: 960,
        theme: "dark",
      },
      {
        name: "movie-light-1440",
        url: "/title/movie/90101",
        payload: FULL_MOVIE,
        width: 1440,
        height: 960,
        theme: "light",
      },
      {
        name: "movie-dark-390",
        url: "/title/movie/90101",
        payload: FULL_MOVIE,
        width: 390,
        height: 844,
        theme: "dark",
      },
      {
        name: "show-dark-1440",
        url: "/title/show/90201",
        payload: TV_SHOW,
        width: 1440,
        height: 960,
        theme: "dark",
      },
      {
        name: "missing-dark-1440",
        url: "/title/movie/90301",
        payload: NOT_IN_LIBRARY,
        width: 1440,
        height: 900,
        theme: "dark",
      },
    ];

    for (const c of cases) {
      await page.setViewportSize({ width: c.width, height: c.height });
      await stubTitleApis(page, {
          detailPayload: c.payload,
        relations: c.payload === FULL_MOVIE ? RELATIONS_FULL : { items: [] },
        theme: c.theme,
      });
      await page.goto(c.url);
      await expect(page.getByTestId("td-new-root")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      const serious = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(serious, `${c.name}: ${JSON.stringify(serious, null, 2)}`).toEqual(
        [],
      );
    }
  });

  for (const size of [
    { width: 1440, height: 900 },
    { width: 1024, height: 1100 },
    { width: 390, height: 844 },
  ]) {
    test(`Lights Up shows the artwork above readable words at ${size.width} px`, async ({ page }) => {
      await page.setViewportSize(size);
      const payload = {
        ...FULL_MOVIE,
        title: "The Long and Winding Harbor Watch of the Northern Shoals and Everyone Who Sailed There",
        backdrop_url: "/hero-black.png",
      };
      await stubTitleApis(page, { detailPayload: payload, theme: "light" });
      await page.route("**/hero-black.png", (route) => route.fulfill({ contentType: "image/png", body: plainPng(0) }));
      await page.goto("/title/movie/90101");
      await page.evaluate(() => (document.documentElement.dataset.theme = "lights-up"));
      await expectHeroArtwork(page, "[data-testid=td-hero]", { x: 0.7, y: size.width < 700 ? 0.2 : 0.12 });
    });
  }
});
