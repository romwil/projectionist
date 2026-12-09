import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const SAMPLE_POSTER =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="450"><rect width="300" height="450" fill="#2b2620"/><rect x="24" y="36" width="252" height="220" rx="8" fill="#463a2a"/></svg>',
  );

interface MockItem {
  id: number;
  rating_key: string;
  media_type: "movie" | "show";
  kind: "movie" | "show";
  title: string;
  year: number;
  runtime_min: number;
  vote_average: number;
  watched: boolean;
  poster_url: string;
  in_library: boolean;
}

const RAINY_ITEMS: MockItem[] = [
  {
    id: 1,
    rating_key: "rk-rain-1",
    media_type: "movie",
    kind: "movie",
    title: "Lantern Harbor",
    year: 2018,
    runtime_min: 92,
    vote_average: 8.4,
    watched: false,
    poster_url: SAMPLE_POSTER,
    in_library: true,
  },
  {
    id: 2,
    rating_key: "rk-rain-2",
    media_type: "movie",
    kind: "movie",
    title: "Amber Postcard",
    year: 2021,
    runtime_min: 118,
    vote_average: 8.9,
    watched: true,
    poster_url: SAMPLE_POSTER,
    in_library: true,
  },
  {
    id: 3,
    rating_key: "rk-rain-3",
    media_type: "show",
    kind: "show",
    title: "Kettle Street",
    year: 2023,
    runtime_min: 44,
    vote_average: 8.1,
    watched: false,
    poster_url: SAMPLE_POSTER,
    in_library: true,
  },
  {
    id: 4,
    rating_key: "rk-rain-4",
    media_type: "movie",
    kind: "movie",
    title: "Quiet Orchard",
    year: 2015,
    runtime_min: 88,
    vote_average: 7.8,
    watched: true,
    poster_url: SAMPLE_POSTER,
    in_library: true,
  },
];

const SUNDAY_ITEMS: MockItem[] = [
  {
    id: 10,
    rating_key: "rk-sun-1",
    media_type: "movie",
    kind: "movie",
    title: "Copper Compass",
    year: 2019,
    runtime_min: 104,
    vote_average: 8.3,
    watched: false,
    poster_url: SAMPLE_POSTER,
    in_library: true,
  },
  {
    id: 11,
    rating_key: "rk-sun-2",
    media_type: "movie",
    kind: "movie",
    title: "Harbor Bell",
    year: 2016,
    runtime_min: 96,
    vote_average: 7.9,
    watched: false,
    poster_url: SAMPLE_POSTER,
    in_library: true,
  },
];

function computeCounts(pool: MockItem[]) {
  return {
    all: pool.length,
    movie: pool.filter((it) => it.kind === "movie").length,
    show: pool.filter((it) => it.kind === "show").length,
    under_100: pool.filter((it) => it.runtime_min <= 100).length,
    unseen: pool.filter((it) => !it.watched).length,
  };
}

function filterAndSort(pool: MockItem[], url: URL): MockItem[] {
  const type = (url.searchParams.get("type") || "all").toLowerCase();
  const maxRuntime = Number(url.searchParams.get("max_runtime") || 0);
  const unseen = url.searchParams.get("unseen") === "true";
  const sort = (url.searchParams.get("sort") || "popular").toLowerCase();

  let out = pool.slice();
  if (type === "movie" || type === "show") {
    out = out.filter((it) => it.kind === type);
  }
  if (maxRuntime > 0) {
    out = out.filter((it) => it.runtime_min <= maxRuntime);
  }
  if (unseen) {
    out = out.filter((it) => !it.watched);
  }
  if (sort === "rating") {
    out.sort((a, b) => b.vote_average - a.vote_average);
  } else if (sort === "year") {
    out.sort((a, b) => b.year - a.year);
  } else if (sort === "runtime") {
    out.sort((a, b) => a.runtime_min - b.runtime_min);
  } else if (sort === "title") {
    out.sort((a, b) => a.title.localeCompare(b.title));
  }
  return out;
}

async function setupExploreTagMocks(
  page: Page,
  opts: {
    theme?: "lights_down" | "lights_up";
    pageSize?: number;
    requests?: string[];
  } = {},
) {
  const theme = opts.theme ?? "lights_down";
  const pageSize = opts.pageSize ?? 28;
  const requests = opts.requests;

  await page.addInitScript((storedTheme: string) => {
    window.localStorage.setItem("projectionist.ui_theme", storedTheme);
    document.documentElement.dataset.theme =
      storedTheme === "lights_up" ? "lights-up" : "lights-down";
  }, theme);

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user: {
          id: "member-42",
          display_name: "Household Member",
          role: "owner",
          ui_theme: theme,
        },
        features: {
          llm_configured: true,
          live_channels_enabled: false,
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
        },
        user: {
          id: "member-42",
          display_name: "Household Member",
          role: "owner",
          ui_theme: theme,
        },
        capabilities: {},
      }),
    });
  });

  await page.route("**/api/explore/tags/**", async (route) => {
    const url = new URL(route.request().url());
    if (requests) {
      requests.push(`${url.pathname}${url.search}`);
    }
    const parts = url.pathname.split("/").filter(Boolean);
    const kind = parts[3] || "";
    const slug = parts[4] || "";

    if (kind === "mood" && slug === "rainy-day-comfort") {
      const filtered = filterAndSort(RAINY_ITEMS, url);
      const offset = Number(url.searchParams.get("offset") || 0);
      const limit = Math.min(Number(url.searchParams.get("limit") || pageSize), pageSize);
      const slice = filtered.slice(offset, offset + limit);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          kind: "mood",
          slug: "rainy-day-comfort",
          title: "Rainy-day comfort",
          description:
            "Warm, forgiving films and series for an unhurried afternoon.",
          counts: computeCounts(RAINY_ITEMS),
          items: slice,
          total: filtered.length,
          limit,
          offset,
          has_more: offset + slice.length < filtered.length,
          nearby: [
            { kind: "mood", slug: "sunday-matinee", title: "Sunday matinee", count: 2 },
            { kind: "mood", slug: "snowed-in", title: "Snowed in", count: 3 },
            { kind: "mood", slug: "quiet-masterpieces", title: "Quiet masterpieces", count: 4 },
          ],
        }),
      });
      return;
    }

    if (kind === "mood" && slug === "sunday-matinee") {
      const filtered = filterAndSort(SUNDAY_ITEMS, url);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          kind: "mood",
          slug: "sunday-matinee",
          title: "Sunday matinee",
          description:
            "Generous storytelling meant for a long, easy weekend afternoon.",
          counts: computeCounts(SUNDAY_ITEMS),
          items: filtered,
          total: filtered.length,
          limit: pageSize,
          offset: 0,
          has_more: false,
          nearby: [
            { kind: "mood", slug: "rainy-day-comfort", title: "Rainy-day comfort", count: 4 },
          ],
        }),
      });
      return;
    }

    await route.fulfill({
      status: 404,
      contentType: "application/json",
      body: JSON.stringify({ detail: "We couldn't find that tag in your library." }),
    });
  });
}

test.describe("Explore tag pages (/explore/tag/:kind/:slug)", () => {
  test("renders header, curator description, posters, filter chips, sort, and URL persistence", async ({
    page,
  }) => {
    const requests: string[] = [];
    await page.setViewportSize({ width: 1440, height: 900 });
    await setupExploreTagMocks(page, { requests });

    await page.goto("/explore/tag/mood/rainy-day-comfort");

    await expect(page.getByTestId("et-eyebrow")).toHaveText("Mood");
    await expect(page.getByTestId("et-title")).toHaveText("Rainy-day comfort");
    await expect(page.getByTestId("et-description")).toContainText(
      "Warm, forgiving films and series",
    );
    await expect(page.getByTestId("et-count-all")).toHaveText("4");
    await expect(page.getByTestId("et-card")).toHaveCount(4);

    // Every poster image loads with non-zero dimensions
    const posterMetrics = await page.locator(".et-poster-frame img").evaluateAll((imgs) =>
      imgs.map((img) => ({
        complete: (img as HTMLImageElement).complete,
        naturalWidth: (img as HTMLImageElement).naturalWidth,
      })),
    );
    expect(posterMetrics.length).toBe(4);
    for (const m of posterMetrics) {
      expect(m.complete).toBe(true);
      expect(m.naturalWidth).toBeGreaterThan(0);
    }

    // Filter: Movies
    await page.getByTestId("et-chip-movie").click();
    await expect(page).toHaveURL(/type=movie/);
    await expect(page.getByTestId("et-chip-movie")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("et-card")).toHaveCount(3);

    // Filter: Under 100 min
    await page.getByTestId("et-chip-under100").click();
    await expect(page).toHaveURL(/max_runtime=100/);
    await expect(page.getByTestId("et-card")).toHaveCount(2);

    // Filter: Not seen yet
    await page.getByTestId("et-chip-unseen").click();
    await expect(page).toHaveURL(/unseen=true/);
    await expect(page.getByTestId("et-card")).toHaveCount(1);
    await expect(page.getByTestId("et-card").first()).toContainText("Lantern Harbor");

    // Sort: Highest rated
    await page.getByTestId("et-chip-all").click();
    await expect(page.getByTestId("et-card")).toHaveCount(4);
    await page.getByTestId("et-sort-select").selectOption("rating");
    await expect(page).toHaveURL(/sort=rating/);
    await expect(page.getByTestId("et-card").first()).toContainText("Amber Postcard");

    // Reload preserves URL query params
    await page.reload();
    await expect(page.getByTestId("et-sort-select")).toHaveValue("rating");
    await expect(page.getByTestId("et-card").first()).toContainText("Amber Postcard");

    // Empty filtered state + Clear filters button
    await page.goto("/explore/tag/mood/rainy-day-comfort?type=show&unseen=true&max_runtime=30");
    await expect(page.getByTestId("et-empty")).toBeVisible();
    await page.getByTestId("et-clear-filters").click();
    await expect(page.getByTestId("et-card")).toHaveCount(4);
  });

  test("supports load more pagination and clicking a Nearby chip", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setupExploreTagMocks(page, { pageSize: 2 });

    await page.goto("/explore/tag/mood/rainy-day-comfort");
    await expect(page.getByTestId("et-card")).toHaveCount(2);
    await expect(page.getByTestId("et-load-more")).toBeVisible();

    await page.getByTestId("et-load-more").click();
    await expect(page.getByTestId("et-card")).toHaveCount(4);
    await expect(page.getByTestId("et-load-more")).toHaveCount(0);

    // Click a Nearby mood chip
    await expect(page.getByTestId("et-nearby")).toBeVisible();
    await page.getByTestId("et-nearby-chip").filter({ hasText: "Sunday matinee" }).click();
    await expect(page).toHaveURL(/\/explore\/tag\/mood\/sunday-matinee$/);
    await expect(page.getByTestId("et-title")).toHaveText("Sunday matinee");
    await expect(page.getByTestId("et-card")).toHaveCount(2);
    await expect(page.getByTestId("et-card").first()).toContainText("Copper Compass");
  });

  test("unknown tag renders clean recovery state", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await setupExploreTagMocks(page);

    await page.goto("/explore/tag/mood/does-not-exist");
    await expect(page.getByTestId("et-error")).toBeVisible();
    await expect(page.getByTestId("et-error")).toContainText("Back to Explore");
  });

  test("390px phone viewport has zero horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupExploreTagMocks(page);

    await page.goto("/explore/tag/mood/rainy-day-comfort");
    await expect(page.getByTestId("et-title")).toHaveText("Rainy-day comfort");
    await expect(page.getByTestId("et-card")).toHaveCount(4);

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflow).toBe(false);
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`passes WCAG 2 A/AA axe audit in ${theme}`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await setupExploreTagMocks(page, { theme });

      await page.goto("/explore/tag/mood/rainy-day-comfort");
      await expect(page.getByTestId("et-title")).toHaveText("Rainy-day comfort");
      await expect(page.getByTestId("et-card")).toHaveCount(4);
      await expect(page.locator("html")).toHaveAttribute(
        "data-theme",
        theme === "lights_up" ? "lights-up" : "lights-down",
      );

      const axe = await new AxeBuilder({ page })
        .include('[data-testid="et-root"]')
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();

      expect(axe.violations, JSON.stringify(axe.violations, null, 2)).toEqual([]);
    });
  }
});
