import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Watch Item 11 Part 9 — The movie end card, new look:
 *  - With New look ON: when a movie ends, the video frame stays mounted and shrinks
 *    into the top-left frame, and the end card renders in the Up next family with
 *    the shared Poster, "You finished [Title]", the rating control (preserving
 *    rating API submission + saved state), "More like this" (navigates to the
 *    title's related rail `#related`), and "Back to the title".
 *  - Respects `prefers-reduced-motion: reduce` on the shrunk video transition.
 *  - With New look OFF: classic `theater-end-card` + classic `EndCardRatingPrompt`
 *    stay 100% unchanged and do not shrink the video.
 *  - WCAG 2 A/AA axe-core audit in both `lights_down` and `lights_up`.
 */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=",
  "base64",
);

const MOVIE_DETAIL = {
  media_type: "movie",
  title: "[Sample film]",
  year: 2021,
  tmdb_id: 90501,
  rating_key: "rk-movie-90501",
  plex_rating_key: "rk-movie-90501",
  in_library: true,
  poster_url:
    "/api/library/art/movie/rk-movie-90501?id_type=rating_key&kind=poster",
  backdrop_url: "",
  overview: "A quiet architectural study of a winter ferry crossing.",
  genres: ["Drama", "Mystery"],
  runtime_minutes: 108,
  content_rating: "PG-13",
  rating: 7.9,
  user_stars: 0,
  directors: ["Alex Rivera"],
  cast: ["Jordan Lee", "Morgan Patel"],
  credits: [
    {
      name: "Alex Rivera",
      department: "Directing",
      job: "Director",
      tmdb_person_id: 701,
    },
    {
      name: "Jordan Lee",
      department: "Acting",
      character: "Sam",
      tmdb_person_id: 702,
    },
  ],
  curator: { name: "Clara", accent: "#d97706", initial: "C" },
  reason: null,
  resume: null,
  on_list: false,
  watchlist_pin_id: null,
  playability: null,
};

const MOVIE_RELATIONS = {
  items: [
    {
      relation: "neighbor",
      why: { label: "Shared mood", detail: "quiet coastal journeys" },
      peer: {
        media_type: "movie",
        tmdb_id: 90502,
        rating_key: "rk-movie-90502",
        title: "[Related film one]",
        year: 2019,
        poster_url: "",
      },
    },
    {
      relation: "directed_by",
      peer: {
        media_type: "movie",
        tmdb_id: 90503,
        rating_key: "rk-movie-90503",
        title: "[Related film two]",
        year: 2017,
        poster_url: "",
      },
    },
  ],
};

type StubOptions = {
  theme?: "lights_down" | "lights_up";
};

async function stubMovieWatch(page: Page, opts: StubOptions = {}) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const theme = opts.theme ?? "lights_down";
  const reviewRequests: Record<string, unknown>[] = [];

  await page.addInitScript(
    (t) => {
      window.localStorage.setItem("projectionist.ui_theme", t);
      document.documentElement.dataset.theme = t;
    },
    theme === "lights_up" ? "lights-up" : "lights-down",
  );

  const user = {
    id: "u-member",
    display_name: "Sam",
    role: "member",
    ui_theme: theme,
  };

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: true,
          plex_enabled: true,
          llm_configured: true,
        },
        user,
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
        user,
      }),
    }),
  );

  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        streams: [],
        preferred_languages: ["en"],
      }),
    }),
  );

  await page.route("**/api/library/art/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "image/png",
      body: TINY_PNG,
    }),
  );

  await page.route("**/api/title/*/*/relations*", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOVIE_RELATIONS),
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
      body: JSON.stringify(MOVIE_DETAIL),
    });
  });

  await page.route("**/api/reviews", async (route) => {
    if (route.request().method() === "POST") {
      const payload = JSON.parse(route.request().postData() || "{}");
      reviewRequests.push(payload);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true, stars: payload.stars }),
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "sess-movie-90501",
          stream_url: "/api/library/playback/sess-movie-90501/index.m3u8",
          duration_ms: 6_480_000,
          view_offset_ms: 0,
          title: MOVIE_DETAIL.title,
          year: MOVIE_DETAIL.year,
          media_type: "movie",
          tmdb_id: MOVIE_DETAIL.tmdb_id,
          can_resume: false,
          next_episode: null,
          poster_url: MOVIE_DETAIL.poster_url,
          rating_key: MOVIE_DETAIL.rating_key,
          plex_watch_url:
            "https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2Frk-movie-90501",
        }),
      });
      return;
    }
    if (url.pathname.endsWith(".m3u8")) {
      await route.fulfill({
        status: 200,
        contentType: "application/vnd.apple.mpegurl",
        body: FIXTURE_M3U8,
      });
      return;
    }
    if (req.method() === "POST") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "video/mp2t",
      body: Buffer.from([]),
    });
  });

  return { reviewRequests };
}

async function openMovieAndFinish(page: Page) {
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto(`/watch/${MOVIE_DETAIL.rating_key}`);
  await expect(page.getByTestId("library-player")).toBeVisible();
  await expect(page.getByTestId("library-player-video")).toBeAttached();
  await page.evaluate(() => {
    const video = document.querySelector("video");
    if (video) video.dispatchEvent(new Event("ended"));
  });
}

test.describe("Watch Item 11 Part 9 — The movie end card, new look", () => {
  /** A film that ends the way a browser ends it: paused on its last frame, and play() starts it from an earlier place. */
  async function finishWhileAway(page: Page) {
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto(`/watch/${MOVIE_DETAIL.rating_key}`);
    await expect(page.getByTestId("library-player-video")).toBeAttached();
    await expect(page.locator(".library-watch")).toBeVisible();
    await page.waitForTimeout(500);
    await page.evaluate(() => {
      const video = document.querySelector("video") as any;
      const film = ((window as any).film = { at: 5390, paused: false, ended: false, plays: 0 });
      Object.defineProperty(video, "paused", { configurable: true, get: () => film.paused });
      Object.defineProperty(video, "ended", { configurable: true, get: () => film.ended });
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => film.at, set: (at) => (film.at = at) });
      video.play = async () => {
        film.plays += 1;
        if (film.ended) film.at = 3000;
        film.ended = false;
        film.paused = false;
      };
      (window as any).look = (state: string) => {
        Object.defineProperty(document, "visibilityState", { configurable: true, get: () => state });
        document.dispatchEvent(new Event("visibilitychange"));
      };
      (window as any).look("hidden");
      Object.assign(film, { at: 5395, paused: true, ended: true });
      video.dispatchEvent(new Event("ended"));
    });
    await expect(page.locator(".library-watch")).toHaveAttribute("data-end-card", "movie");
  }

  test("a film that ended while you were away stays ended when you come back", async ({ page }) => {
    await stubMovieWatch(page);
    await finishWhileAway(page);
    await page.evaluate(() => (window as any).look("visible"));
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => (window as any).film)).toEqual({ at: 5395, paused: true, ended: true, plays: 0 });
  });

  test("Space does not start a finished film behind the card", async ({ page }) => {
    await stubMovieWatch(page);
    await finishWhileAway(page);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur?.());
    await page.keyboard.press("Space");
    await page.waitForTimeout(300);
    expect(await page.evaluate(() => (window as any).film.plays)).toBe(0);
  });

  test("leaving the card saves the end of the film, whatever the picture did since", async ({ page }) => {
    await stubMovieWatch(page);
    const places: number[] = [];
    page.on("request", (request) => {
      if (request.method() !== "POST" || !/\/(progress|stop)$/.test(new URL(request.url()).pathname)) return;
      const at = request.postDataJSON()?.time_ms;
      if (at != null) places.push(at);
    });
    await finishWhileAway(page);
    await expect.poll(() => places.at(-1)).toBe(5_395_000);
    places.length = 0;
    await page.evaluate(() => {
      Object.assign((window as any).film, { at: 3010, ended: false, paused: false });
      document.querySelector("video")!.dispatchEvent(new Event("timeupdate"));
    });
    await page.evaluate(() => {
      history.pushState({}, "", "/explore");
      dispatchEvent(new PopStateEvent("popstate"));
    });
    await expect(page.getByTestId("library-player")).toHaveCount(0);
    await expect.poll(() => places.length).toBeGreaterThan(0);
    expect(places.filter((at) => at !== 5_395_000)).toEqual([]);
  });

  test("New look ON: shrinks video to top-left, renders poster + heading + rating control, and saves rating", async ({
    page,
  }) => {
    const { reviewRequests } = await stubMovieWatch(page);
    await openMovieAndFinish(page);

    await expect(page.locator(".library-watch")).toHaveAttribute(
      "data-end-card",
      "movie",
    );

    const video = page.getByTestId("library-player-video");
    await expect(video).toBeVisible();

    const card = page.getByTestId("library-end-card");
    await expect(card).toBeVisible();
    await expect(card).toHaveClass(/pl-endcard/);
    await expect(page.getByTestId("pl-end-card-title")).toHaveText(
      "You finished [Sample film]",
    );

    const poster = page.getByTestId("pl-end-card-poster");
    await expect(poster).toBeVisible();
    await expect(poster.locator("img")).toHaveAttribute(
      "src",
      MOVIE_DETAIL.poster_url,
    );

    // Wait for the 400ms shrink transform to settle, then verify top-left ~50% geometry.
    await expect
      .poll(async () => {
        const box = await video.boundingBox();
        return box
          ? {
              x: Math.round(box.x),
              y: Math.round(box.y),
              w: Math.round(box.width),
            }
          : null;
      })
      .toEqual({ x: 32, y: 96, w: 720 });

    // Classic rating skip button is not rendered for movie end card.
    await expect(page.getByTestId("library-end-card-rate-skip")).toHaveCount(0);

    // Rate 4.5 stars and save.
    await page.getByTestId("review-star-4.5").click();
    await page.getByTestId("library-end-card-rate-save").click();

    await expect.poll(() => reviewRequests.length).toBe(1);
    expect(reviewRequests[0]).toMatchObject({
      media_type: "movie",
      title: "[Sample film]",
      tmdb_id: 90501,
      rating_key: "rk-movie-90501",
      stars: 4.5,
      prompted_by: "end_card",
    });
    await expect(
      page.getByTestId("library-end-card-rating-saved"),
    ).toContainText("Saved 4.5★ for [Sample film].");
  });

  test("New look ON: 'More like this' navigates to title page related rail (#related)", async ({
    page,
  }) => {
    await stubMovieWatch(page);
    await openMovieAndFinish(page);

    await expect(page.getByTestId("pl-end-more-like-this")).toBeVisible();
    await page.getByTestId("pl-end-more-like-this").click();

    await expect(page).toHaveURL(/\/title\/movie\/90501#related$/);
    const rails = page.getByTestId("td-rails");
    await expect(rails).toBeVisible();
    await expect(rails).toHaveAttribute("id", "related");
    await expect(rails).toContainText("[Related film one]");
  });

  test("New look ON: 'Back to the title' navigates to title detail page", async ({
    page,
  }) => {
    await stubMovieWatch(page);
    await openMovieAndFinish(page);

    await expect(page.getByTestId("pl-end-back-to-title")).toBeVisible();
    await page.getByTestId("pl-end-back-to-title").click();

    await expect(page).toHaveURL(/\/title\/movie\/90501$/);
    await expect(
      page.getByRole("heading", { name: "[Sample film]" }),
    ).toBeVisible();
  });

  test("New look ON: respects prefers-reduced-motion on the shrunk video transition", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await stubMovieWatch(page);
    await openMovieAndFinish(page);

    await expect(page.locator(".library-watch")).toHaveAttribute(
      "data-end-card",
      "movie",
    );
    const transitionDuration = await page
      .getByTestId("library-player-video")
      .evaluate((el) => window.getComputedStyle(el).transitionDuration);
    expect(transitionDuration).toBe("0s");
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`WCAG 2 A/AA axe-core audit passes in ${theme} for movie end card`, async ({
      page,
    }) => {
      await stubMovieWatch(page, { theme });
      await openMovieAndFinish(page);

      await expect(page.getByTestId("library-end-card")).toBeVisible();
      const results = await new AxeBuilder({ page })
        .include("[data-testid='library-player']")
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations).toEqual([]);
    });
  }
});
