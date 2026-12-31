import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

const OTHER_MEMBER_SECRET_TITLE = "Secret Foreign Member Documentary";

function buildMockYearInReviewPayload(year = 2026) {
  return {
    year,
    status: "ready",
    available: true,
    opens_on: `${year}-12-01`,
    member_name: "Alex",
    generated_at: `${year}-12-05T10:00:00+00:00`,
    cards: {
      overview: {
        hours_watched: 412,
        hours_label: "412",
        titles_finished: 168,
        favorite_year: 1953,
        favorite_year_label: "1953",
        live_nights: 31,
        headline_accent: "mostly after dark.",
        curator_quote:
          "Forty-one nights of classic mysteries, a brief stretch of quiet dramas, and one favorite you watched twice.",
        curator_name: "The Professor",
        top_posters: [
          {
            rating_key: "rk-101",
            title: "Midnight Harbor",
            year: 1953,
            media_type: "movie",
            thumb_url: "",
            stars: 5,
            minutes: 112,
            completions: 2,
          },
          {
            rating_key: "rk-102",
            title: "Glass Horizon",
            year: 1961,
            media_type: "movie",
            thumb_url: "",
            stars: 4,
            minutes: 104,
            completions: 1,
          },
          {
            rating_key: "rk-103",
            title: "Autumn Signal",
            year: 2024,
            media_type: "show",
            thumb_url: "",
            stars: 5,
            minutes: 420,
            completions: 8,
          },
        ],
      },
      top_titles: {
        headline: "Top titles",
        headline_accent: "the ones that stayed with you.",
        items: [
          {
            rating_key: "rk-101",
            title: "Midnight Harbor",
            year: 1953,
            media_type: "movie",
            thumb_url: "",
            stars: 5,
            minutes: 112,
            completions: 2,
          },
          {
            rating_key: "rk-102",
            title: "Glass Horizon",
            year: 1961,
            media_type: "movie",
            thumb_url: "",
            stars: 4,
            minutes: 104,
            completions: 1,
          },
          {
            rating_key: "rk-103",
            title: "Autumn Signal",
            year: 2024,
            media_type: "show",
            thumb_url: "",
            stars: 5,
            minutes: 420,
            completions: 8,
          },
        ],
        total_movies: 44,
        total_episodes: 124,
        total_shows: 9,
        rewatch_count: 4,
      },
      genre_shift: {
        top_genre: "Mystery",
        top_genre_count: 34,
        previous_top_genre: "Drama",
        genre_change: "up from #3 last year",
        genres: [
          { name: "Mystery", count: 34, share_pct: 38, previous_count: 14, previous_rank: 3 },
          { name: "Drama", count: 27, share_pct: 30, previous_count: 31, previous_rank: 1 },
          { name: "Sci-Fi", count: 16, share_pct: 18, previous_count: 12, previous_rank: 4 },
          { name: "Comedy", count: 12, share_pct: 14, previous_count: 18, previous_rank: 2 },
        ],
      },
      live_nights: {
        live_nights: 31,
        live_hours: 46.5,
        top_channel: "Late Night Cinema",
        headline_accent: "tuned in after hours.",
        note: "31 nights on Live channels, mostly on Late Night Cinema.",
      },
      household_together: {
        household_hours: 964,
        household_titles_count: 412,
        together_nights: 22,
        active_members_count: 3,
        note: "Household totals only — individual titles and histories stay private.",
      },
      next_year: {
        headline: "Next year, try…",
        headline_accent: "unseen titles waiting on your shelf.",
        recommendations: [
          {
            rating_key: "rk-201",
            title: "Paper Lanterns",
            year: 2021,
            media_type: "movie",
            genres: ["Mystery", "Drama"],
            thumb_url: "",
            reason: "Matches your taste for Mystery",
          },
          {
            rating_key: "rk-202",
            title: "Velvet Orbit",
            year: 2023,
            media_type: "movie",
            genres: ["Sci-Fi"],
            thumb_url: "",
            reason: "Unseen in your library",
          },
          {
            rating_key: "rk-203",
            title: "Quiet Cinema",
            year: 2019,
            media_type: "movie",
            genres: ["Drama"],
            thumb_url: "",
            reason: "Highly rated in your library",
          },
        ],
      },
    },
  };
}

async function setupSignedInSession(
  page: Page,
  opts: { theme?: "lights_down" | "lights_up" } = {},
) {
  const theme = opts.theme ?? "lights_down";

  await page.addInitScript(
    ({ storedTheme }) => {
      localStorage.setItem("projectionist.ui_theme", storedTheme);
    },
    { storedTheme: theme },
  );

  await mockFeatures(page, { multi_user_enabled: true });
  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, llm_configured: true },
        auth_methods: ["plex"],
        auth: { mode: "plex", plex_login_enabled: true },
        authenticated: true,
        user: {
          id: "member-1",
          display_name: "Alex",
          role: "member",
          is_youth: false,
          ui_theme: theme,
          ui_font_size: "medium",
        },
      }),
    });
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        user: {
          id: "member-1",
          display_name: "Alex",
          role: "member",
          is_youth: false,
          ui_theme: theme,
          ui_font_size: "medium",
        },
      }),
    });
  });
}

async function assertNoHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(() => {
    const doc = document.documentElement;
    return {
      scrollWidth: doc.scrollWidth,
      clientWidth: doc.clientWidth,
    };
  });
  expect(
    overflow.scrollWidth,
    `Horizontal overflow: scrollWidth=${overflow.scrollWidth} > clientWidth=${overflow.clientWidth}`,
  ).toBeLessThanOrEqual(overflow.clientWidth);
}

async function assertAxeClean(page: Page) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const blocking = results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")),
      summary: v.nodes[0]?.failureSummary,
    }));
  expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
}

test.describe("Year in Review (/year-in-review)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("navigates all 6 cards via buttons, keyboard arrows, and progress dashes, saves PNG card, and enforces Card 5 privacy", async ({
    page,
  }) => {
    await setupSignedInSession(page, { theme: "lights_down" });
    await page.route("**/api/year-in-review/2026", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(buildMockYearInReviewPayload(2026)),
      });
    });

    await page.goto("/year-in-review/2026");

    // Card 1: Overview (matches design/boards/more/year-in-review.html)
    await expect(page.getByTestId("yir-card-overview")).toBeVisible();
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 1 of 6");
    await expect(page.getByTestId("yir-headline")).toContainText("412 hours,");
    await expect(page.getByTestId("yir-headline")).toContainText("mostly after dark.");

    const overviewStats = page.getByTestId("yir-overview-stats");
    await expect(overviewStats).toContainText("412");
    await expect(overviewStats).toContainText("Hours");
    await expect(overviewStats).toContainText("168");
    await expect(overviewStats).toContainText("Titles finished");
    await expect(overviewStats).toContainText("1953");
    await expect(overviewStats).toContainText("Favourite year");
    await expect(overviewStats).toContainText("31");
    await expect(overviewStats).toContainText("Live nights");

    await expect(page.getByTestId("yir-curator-quote")).toContainText("Forty-one nights");
    await expect(page.getByTestId("yir-curator-quote")).toContainText("The Professor");
    const quoteFace = await page.getByTestId("yir-curator-quote").evaluate((el) => {
      const style = getComputedStyle(el);
      return { family: style.fontFamily, italic: style.fontStyle };
    });
    expect(quoteFace.family).toMatch(/IBM Plex Serif/i);
    expect(quoteFace.italic).toBe("italic");
    await expect(page.getByTestId("yir-overview-posters").locator("a")).toHaveCount(3);
    await expect(page.getByTestId("yir-prev")).toBeDisabled();
    await assertNoHorizontalOverflow(page);

    // Save card action downloads PNG and displays toast
    const downloadPromise = page.waitForEvent("download");
    await page.getByTestId("yir-save-card").click();
    const download = await downloadPromise;
    expect(download.suggestedFilename()).toBe("projectionist-year-in-review-2026-card-1.png");
    await expect(page.getByTestId("yir-share-toast")).toContainText("Saved card 1 of 6 as PNG");

    // Card 2 via Next button
    await page.getByTestId("yir-next").click();
    await expect(page.getByTestId("yir-card-top-titles")).toBeVisible();
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 2 of 6");
    await expect(page.getByTestId("yir-card-top-titles")).toContainText("Midnight Harbor");

    // Card 3 via ArrowRight keyboard shortcut
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("yir-card-genre-shift")).toBeVisible();
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 3 of 6");
    await expect(page.getByTestId("yir-card-genre-shift")).toContainText("Mystery");
    await expect(page.getByTestId("yir-card-genre-shift")).toContainText("up from #3 last year");

    // Card 4 via ArrowRight keyboard shortcut
    await page.keyboard.press("ArrowRight");
    await expect(page.getByTestId("yir-card-live-nights")).toBeVisible();
    await expect(page.getByTestId("yir-card-live-nights")).toContainText("Late Night Cinema");

    // Card 5 via progress dash click
    await page.getByTestId("yir-dash-5").click();
    const card5 = page.getByTestId("yir-card-household");
    await expect(card5).toBeVisible();
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 5 of 6");
    await expect(card5).toContainText("964");
    await expect(card5).toContainText("412");
    await expect(card5).toContainText("22");
    await expect(card5).toContainText("individual titles and histories stay private");
    const card5Text = await card5.innerText();
    expect(card5Text).not.toContain(OTHER_MEMBER_SECRET_TITLE);
    expect(card5Text).not.toContain("Midnight Harbor");

    // Card 6 via Next button
    await page.getByTestId("yir-next").click();
    const card6 = page.getByTestId("yir-card-next-year");
    await expect(card6).toBeVisible();
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 6 of 6");
    await expect(card6).toContainText("Paper Lanterns");
    await expect(card6.locator('a[href*="/title/movie/rk-201"]')).toBeVisible();
    await expect(page.getByTestId("yir-done")).toBeVisible();

    // Go back with ArrowLeft and Previous button
    await page.keyboard.press("ArrowLeft");
    await expect(page.getByTestId("yir-card-household")).toBeVisible();
    await page.getByTestId("yir-prev").click();
    await expect(page.getByTestId("yir-card-live-nights")).toBeVisible();

    // Jump straight back to Card 1 via progress dash
    await page.getByTestId("yir-dash-1").click();
    await expect(page.getByTestId("yir-card-overview")).toBeVisible();
  });

  test("passes axe WCAG 2 A/AA in lights_down and lights_up themes", async ({ page }) => {
    for (const theme of ["lights_down", "lights_up"] as const) {
      await setupSignedInSession(page, { theme });
      await page.route("**/api/year-in-review/2026", async (route) => {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(buildMockYearInReviewPayload(2026)),
        });
      });

      await page.goto("/year-in-review/2026");
      await expect(page.getByTestId("yir-card-overview")).toBeVisible();
      await assertAxeClean(page);

      await page.getByTestId("yir-dash-5").click();
      await expect(page.getByTestId("yir-card-household")).toBeVisible();
      await assertAxeClean(page);
    }
  });

  test("renders cleanly on phone (390×844) with zero horizontal overflow across cards", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupSignedInSession(page, { theme: "lights_down" });
    await page.route("**/api/year-in-review/2026", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(buildMockYearInReviewPayload(2026)),
      });
    });

    await page.goto("/year-in-review/2026");
    await expect(page.getByTestId("yir-card-overview")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    const shareBox = await page.getByTestId("yir-save-card").boundingBox();
    const nextBox = await page.getByTestId("yir-next").boundingBox();
    expect(shareBox?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(nextBox?.height ?? 0).toBeGreaterThanOrEqual(44);

    const quoteText = page.getByTestId("yir-curator-quote").locator(".yir-quote-text");
    const quoteLines = await quoteText.evaluate((el) => {
      const style = getComputedStyle(el);
      const lineHeight = Number.parseFloat(style.lineHeight);
      return lineHeight > 0 ? el.getBoundingClientRect().height / lineHeight : 0;
    });
    expect(quoteLines).toBeLessThanOrEqual(5.2);
    await expect(page.getByTestId("yir-curator-quote")).toContainText("The Professor");

    for (let idx = 2; idx <= 6; idx++) {
      await page.getByTestId(`yir-dash-${idx}`).click();
      await assertNoHorizontalOverflow(page);
    }
  });

  test("reduced motion still swaps cards with a plain change", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await setupSignedInSession(page, { theme: "lights_down" });
    await page.route("**/api/year-in-review/2026", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(buildMockYearInReviewPayload(2026)),
      });
    });
    await page.goto("/year-in-review/2026");
    await expect(page.getByTestId("yir-card-overview")).toBeVisible();
    await page.getByTestId("yir-next").click();
    await expect(page.getByTestId("yir-card-top-titles")).toBeVisible();
    await expect(page.getByTestId("yir-card-overview")).toHaveCount(0);
  });

  test("shows graceful pre-December-1 notice and empty-year state", async ({ page }) => {
    await setupSignedInSession(page, { theme: "lights_down" });
    await page.route("**/api/year-in-review/2026", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          year: 2026,
          status: "not_open_yet",
          available: false,
          opens_on: "2026-12-01",
          member_name: "Alex",
          cards: null,
        }),
      });
    });
    await page.route("**/api/year-in-review/2025", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          year: 2025,
          status: "empty",
          available: true,
          opens_on: "2025-12-01",
          member_name: "Alex",
          cards: null,
        }),
      });
    });

    await page.goto("/year-in-review/2026");
    await expect(page.getByTestId("yir-not-open")).toBeVisible();
    await expect(page.getByTestId("yir-not-open")).toContainText("December 1, 2026");

    await page.getByTestId("yir-view-previous-year").click();
    await expect(page.getByTestId("yir-empty")).toBeVisible();
    await expect(page.getByTestId("yir-empty")).toContainText("Quiet year so far");
  });

  test("skips cards missing from the payload and supports Add all three to a list on Card 6", async ({
    page,
  }) => {
    await setupSignedInSession(page, { theme: "lights_down" });
    const full = buildMockYearInReviewPayload(2026);
    const partialPayload = {
      ...full,
      cards: {
        overview: full.cards.overview,
        top_titles: full.cards.top_titles,
        genre_shift: full.cards.genre_shift,
        live_nights: { live_nights: 0, live_hours: 0, top_channel: "" },
        household_together: null,
        next_year: full.cards.next_year,
      },
    };
    await page.route("**/api/year-in-review/2026", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(partialPayload),
      });
    });

    const createdItems: Array<Record<string, unknown>> = [];
    await page.route("**/api/lists", async (route) => {
      if (route.request().method() === "POST") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ id: "list-next-year-2027", title: "Next year (2027)" }),
        });
        return;
      }
      await route.fallback();
    });
    await page.route("**/api/lists/list-next-year-2027/items", async (route) => {
      createdItems.push(route.request().postDataJSON());
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
    });

    await page.goto("/year-in-review/2026");
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 1 of 4");
    await expect(page.getByTestId("yir-progress-dashes").getByRole("tab")).toHaveCount(4);

    // Jump directly to card 4 of 4 (Next year) since live_nights & household_together were skipped
    await page.getByTestId("yir-dash-4").click();
    await expect(page.getByTestId("yir-card-next-year")).toBeVisible();
    await expect(page.getByTestId("yir-meta-crumb")).toHaveText("2026 · Alex · 4 of 4");

    await page.getByTestId("yir-add-all-to-list").click();
    await expect(page.getByTestId("yir-open-created-list")).toBeVisible();
    expect(createdItems).toHaveLength(3);
  });
});
