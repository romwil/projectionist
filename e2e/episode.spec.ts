import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

// Placeholder titles only.
const SHOW = {
  id: 40,
  title: "Harbor Lights",
  rating_key: "show-40",
  tmdb_id: 4040,
  tvdb_id: null,
  poster_url: "",
  backdrop_url: "",
  content_rating: "TV-14",
  genres: ["Drama", "Mystery"],
  year: 2019,
};

function season2(currentKey: string, progress: Record<string, any> = {}) {
  return [3, 4, 5, 6, 7].map((n) => ({
    rating_key: `ep-2${n}`,
    title: `Tide Table ${n}`,
    episode_number: n,
    runtime_minutes: 58,
    still_url: null,
    progress: progress[`ep-2${n}`] || {
      offset_ms: 0,
      duration_ms: 0,
      completed: false,
    },
    current: `ep-2${n}` === currentKey,
  }));
}

function episodePayload({
  key = "ep-25",
  number = 5,
  resume = true,
  prev = {
    rating_key: "ep-24",
    title: "Tide Table 4",
    season_number: 2,
    episode_number: 4,
    still_url: null,
  },
  next = {
    rating_key: "ep-26",
    title: "Tide Table 6",
    season_number: 2,
    episode_number: 6,
    still_url: null,
  },
}: Record<string, any> = {}) {
  const progress = resume
    ? { offset_ms: 2_400_000, duration_ms: 3_480_000, completed: false }
    : { offset_ms: 0, duration_ms: 0, completed: false };
  return {
    media_type: "episode",
    episode: {
      id: 900 + number,
      show_title: SHOW.title,
      rating_key: key,
      season_number: 2,
      episode_number: number,
      title: `Tide Table ${number}`,
      runtime_minutes: 58,
      view_count: 7,
      unwatched: false,
      file_size: 3.1 * 1024 ** 3,
      aired_at: "2003-07-13",
      summary:
        "A harbor pilot finds the tide tables have been quietly rewritten. Her brother insists nothing changed, the night shift remembers otherwise, and a ferry that should not exist keeps arriving on time. This synopsis runs long enough to show More.",
    },
    show: SHOW,
    prev_episode: prev,
    next_episode: next,
    season_number: 2,
    episode_number: number,
    progress,
    plex_machine_id: "srv-demo",
    watched: false,
    resume: resume
      ? { offset_ms: 2_400_000, duration_ms: 3_480_000, minutes_left: 18 }
      : null,
    still_url: null,
    facts_from: "https://www.tvmaze.com/episodes/1/example",
    guest_stars: [
      {
        name: "Robin Placeholder",
        tmdb_person_id: 801,
        character: "Ferry Captain",
        profile_url: "",
      },
      {
        name: "Sam Example",
        tmdb_person_id: 802,
        character: "Night Clerk",
        profile_url: "",
      },
    ],
    writers: [{ name: "Jo Writer", tmdb_person_id: 803 }],
    directors: [{ name: "Lee Director", tmdb_person_id: 804 }],
    season_episodes: season2(key, {
      "ep-23": { completed: true, offset_ms: 0, duration_ms: 0 },
      "ep-24": { completed: true, offset_ms: 0, duration_ms: 0 },
      [key]: progress,
    }),
  };
}

async function stubEpisodeApis(
  page: Page,
  {
    theme = "lights-down",
    payloads = { "ep-25": episodePayload() } as Record<string, any>,
    onWatched,
  }: {
    theme?: "lights-down" | "lights-up";
    payloads?: Record<string, any>;
    onWatched?: (body: any) => void;
  } = {},
) {
  await page.addInitScript((t) => {
    window.localStorage.setItem("projectionist.ui_theme", t);
    document.documentElement.dataset.theme = t;
  }, theme);
  const user = {
    id: "u-owner",
    display_name: "Alex",
    role: "owner",
  };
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
  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        multi_user_enabled: true,
        authenticated: true,
        user,
        features: {},
        capabilities: {},
      }),
    }),
  );
  await page.route("**/api/library/tv/episode/*", (route) => {
    const key = decodeURIComponent(
      route.request().url().split("/").pop() || "",
    );
    const body = payloads[key];
    return body
      ? route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(body),
        })
      : route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Episode not found" }),
        });
  });
  await page.route("**/api/library/items/watched", (route) => {
    onWatched?.(route.request().postDataJSON());
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: true }),
    });
  });
}

test.describe("Episode detail", () => {
  test("the page tells the server which episode may be played next, once", async ({ page }) => {
    await stubEpisodeApis(page);
    const asked: string[] = [];
    await page.route("**/api/playback/prepare", async (route) => {
      asked.push(route.request().postDataJSON().rating_key);
      await route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "no" }) });
    });
    await page.goto("/title/episode/ep-25");
    await expect(page.locator(".epd-root")).toBeVisible();
    await expect.poll(() => asked).toEqual(["ep-25"]);
    // A refusal changes nothing on the page, and it does not ask again.
    await page.waitForTimeout(800);
    expect(asked).toEqual(["ep-25"]);
    await expect(page.locator(".epd-root")).toBeVisible();
  });

  test("breadcrumb, details, member resume, Start over, guest cast and crew", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await stubEpisodeApis(page);
    await page.goto("/title/episode/ep-25");
    await expect(page.locator(".epd-root")).toBeVisible();

    const crumb = page.getByTestId("episode-detail-breadcrumb");
    await expect(crumb).toContainText("Harbor Lights");
    await expect(crumb).toContainText("Season 2");
    await expect(crumb).toContainText("Episode 5");
    await expect(
      page.getByTestId("episode-detail-season-link"),
    ).toHaveAttribute("href", /\/title\/show\/4040\?season=2$/);

    await expect(page.getByTestId("episode-detail-code")).toHaveText(
      "Season 2 · Episode 5",
    );
    await expect(page.getByTestId("episode-detail-title")).toHaveText(
      "Tide Table 5",
    );
    await expect(page.getByTestId("episode-detail-facts")).toContainText(
      "Aired Sunday, 13 Jul 2003",
    );
    await expect(page.getByTestId("episode-detail-facts")).toContainText(
      "TV-14",
    );
    await expect(page.getByTestId("episode-detail-play")).toContainText(
      "Resume · 18 min left",
    );
    await expect(page.getByTestId("episode-detail-play")).toHaveAttribute(
      "href",
      /\/watch\/ep-25/,
    );
    await page.getByTestId("play-from-start-toggle").click();
    await expect(page.getByTestId("play-from-start")).toHaveAttribute("href", /start_over=1/);
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("episode-detail-your-progress")).toHaveText(
      "40 of 58 min",
    );
    await expect(page.getByTestId("episode-detail-guests")).toContainText(
      "Ferry Captain",
    );
    await expect(page.getByTestId("episode-detail-crew")).toContainText(
      "Jo Writer · Writer",
    );
    await expect(page.getByTestId("episode-detail-crew")).toContainText(
      "Lee Director · Director",
    );
    await expect(
      page.getByTestId("episode-detail-crew").getByRole("link").first(),
    ).toHaveAttribute("href", "/person/803");

    // More opens Open in Plex.
    await page.getByTestId("episode-detail-cta-more").click();
    await expect(page.getByTestId("episode-detail-plex")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("episode-detail-plex")).toHaveCount(0);
  });

  test("not started: Play, no Start over, no progress row", async ({
    page,
  }) => {
    await stubEpisodeApis(page, {
      payloads: { "ep-25": episodePayload({ resume: false }) },
    });
    await page.goto("/title/episode/ep-25");
    await expect(page.getByTestId("episode-detail-play")).toHaveText(
      /^\s*play_arrow\s*Play\s*$/,
    );
    await expect(page.getByTestId("play-from-start-toggle")).toHaveCount(0);
    await expect(page.getByTestId("episode-detail-your-progress")).toHaveCount(
      0,
    );
  });

  test("Mark watched posts this episode and flips the button", async ({
    page,
  }) => {
    let body: any = null;
    await stubEpisodeApis(page, { onWatched: (b) => (body = b) });
    await page.goto("/title/episode/ep-25");
    const btn = page.getByTestId("episode-detail-watched");
    await expect(btn).toHaveAttribute("aria-pressed", "false");
    await btn.click();
    await expect(btn).toHaveAttribute("aria-pressed", "true");
    expect(body).toEqual({ rating_key: "ep-25", watched: true });
  });

  test("season strip marks the current episode; Previous/Next cross seasons", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await stubEpisodeApis(page, {
      payloads: {
        "ep-25": episodePayload(),
        "ep-27": episodePayload({
          key: "ep-27",
          number: 7,
          resume: false,
          prev: {
            rating_key: "ep-26",
            title: "Tide Table 6",
            season_number: 2,
            episode_number: 6,
          },
          next: {
            rating_key: "ep-31",
            title: "New Water",
            season_number: 3,
            episode_number: 1,
          },
        }),
      },
    });
    await page.goto("/title/episode/ep-25");
    const cards = page.getByTestId("episode-detail-season-card");
    await expect(cards).toHaveCount(5);
    await expect(cards.nth(0)).toContainText("E3 · Watched");
    await expect(cards.nth(2)).toContainText("E5 · Now viewing");
    await expect(cards.nth(2)).toHaveClass(/is-current/);
    await expect(page.getByTestId("episode-detail-prev")).toContainText(
      "Previous · E4",
    );
    await expect(page.getByTestId("episode-detail-next")).toContainText(
      "Next · E6",
    );

    await cards.nth(4).getByRole("link").click();
    await expect(page).toHaveURL(/\/title\/episode\/ep-27/);
    await expect(page.getByTestId("episode-detail-title")).toHaveText(
      "Tide Table 7",
    );
    await expect(page.getByTestId("episode-detail-next")).toContainText(
      "Next · S3 · E1",
    );
    await expect(page.getByTestId("episode-detail-next")).toHaveAttribute(
      "href",
      /ep-31/,
    );
  });

  test("phone layout: still on top, list strip, no overflow", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await stubEpisodeApis(page);
    await page.goto("/title/episode/ep-25");
    await expect(page.locator(".epd-root")).toBeVisible();
    const stillTop = await page
      .getByTestId("episode-detail-still")
      .boundingBox();
    const crumbTop = await page
      .getByTestId("episode-detail-breadcrumb")
      .boundingBox();
    expect(stillTop && crumbTop && stillTop.y < crumbTop.y).toBeTruthy();
    await expect(page.getByTestId("episode-detail-share")).toBeHidden();
    const overflow = await page.evaluate(
      () =>
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });

  test("passes WCAG 2.1 AA axe audits (dark, Lights Up, phone)", async ({
    page,
  }) => {
    const cases = [
      {
        name: "dark-1440",
        width: 1440,
        height: 1000,
        theme: "lights-down" as const,
      },
      {
        name: "light-1440",
        width: 1440,
        height: 1000,
        theme: "lights-up" as const,
      },
      {
        name: "dark-390",
        width: 390,
        height: 844,
        theme: "lights-down" as const,
      },
    ];
    for (const c of cases) {
      await page.setViewportSize({ width: c.width, height: c.height });
      await stubEpisodeApis(page, { theme: c.theme });
      await page.goto("/title/episode/ep-25");
      await expect(page.locator(".epd-root")).toBeVisible();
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
});
