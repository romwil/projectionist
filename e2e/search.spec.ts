import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const POSTER_SVG =
  "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='200' height='300'%3E%3Crect width='200' height='300' fill='%23232732'/%3E%3C/svg%3E";

const SAMPLE_TITLES = [
  {
    id: 101,
    rating_key: "rk-101",
    plex_rating_key: "rk-101",
    title: "Harbor Signal",
    year: 1984,
    media_type: "movie",
    genres: ["Mystery", "Noir"],
    duration_ms: 112 * 60 * 1000,
    view_count: 1,
    view_offset_ms: 0,
    summary: "A coastal signal officer tracks a vanished freighter through midnight fog.",
    poster_url: POSTER_SVG,
  },
  {
    id: 102,
    rating_key: "rk-102",
    plex_rating_key: "rk-102",
    title: "Harbor Signal: Afterlight",
    year: 2019,
    media_type: "movie",
    genres: ["Sci-Fi"],
    duration_ms: 128 * 60 * 1000,
    view_count: 0,
    view_offset_ms: 42 * 60 * 1000,
    summary: "Decades later, a harbor archivist decodes the original coastal signal.",
    poster_url: POSTER_SVG,
  },
  {
    id: 103,
    rating_key: "rk-103",
    plex_rating_key: "rk-103",
    title: "Paper Lanterns",
    year: 1996,
    media_type: "movie",
    genres: ["Drama"],
    duration_ms: 98 * 60 * 1000,
    view_count: 0,
    view_offset_ms: 0,
    summary: "An inspector follows a coded harbor signal hidden inside old postcards.",
    poster_url: POSTER_SVG,
  },
];

const SAMPLE_BEYOND = [
  {
    title: "Harbor of Echoes",
    year: 2023,
    media_type: "movie",
    tmdb_id: 90011,
    in_library: false,
    already_queued: false,
    poster_url: POSTER_SVG,
  },
  {
    title: "Distant Lighthouse",
    year: 2021,
    media_type: "movie",
    tmdb_id: 90012,
    in_library: false,
    already_queued: true,
    poster_url: POSTER_SVG,
  },
];

async function stubSearchShell(page: Page, theme: "lights-down" | "lights-up" = "lights-down") {
  await page.addInitScript(
    ({ selectedTheme }) => {
      window.localStorage.setItem("projectionist.theme", selectedTheme);
      document.documentElement.dataset.look = "new";
      document.documentElement.dataset.theme = selectedTheme;
    },
    { selectedTheme: theme },
  );
}

async function stubSearchApis(
  page: Page,
  {
    externalStatus = 200,
    externalItems = SAMPLE_BEYOND,
    requestPath = "arr",
    role = "owner",
    theme = "lights-down",
    onExternalHit,
  }: {
    externalStatus?: number;
    externalItems?: typeof SAMPLE_BEYOND;
    requestPath?: "arr" | "seerr";
    role?: "owner" | "member";
    theme?: "lights-down" | "lights-up";
    onExternalHit?: () => void;
  } = {},
) {
  const userObj = {
    id: role === "owner" ? "u-owner" : "u-member",
    username: role === "owner" ? "owner" : "member",
    role,
    is_youth: false,
    ui_theme: theme,
    autoconfirm_adds: false,
  };

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: true, user: userObj }),
    });
  });

  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        multi_user_enabled: role === "member",
        authenticated: true,
        user: userObj,
        request_path: requestPath,
        features: {
          seerr_enabled: requestPath === "seerr",
          radarr_enabled: requestPath === "arr",
          sonarr_enabled: requestPath === "arr",
        },
        capabilities: {},
      }),
    });
  });

  await page.route("**/api/persona", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        curator_name: "Ada",
        persona_ui: {
          welcome_starters: [
            "A tight mystery under 100 minutes",
            "Something atmospheric for rain",
            "An unwatched gem from the 1990s",
          ],
        },
      }),
    });
  });

  await page.route("**/api/library/aggregate**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        field: "genre",
        buckets: [
          { value: "Mystery", count: 14 },
          { value: "Sci-Fi", count: 19 },
          { value: "Noir", count: 8 },
          { value: "Drama", count: 42 },
        ],
      }),
    });
  });

  await page.route("**/api/library/query**", async (route) => {
    const url = new URL(route.request().url());
    const q = (url.searchParams.get("query") || "").trim().toLowerCase();
    const fts = (url.searchParams.get("fts_query") || "").trim().toLowerCase();
    const needle = q || fts.replace(/"/g, "");

    let items = SAMPLE_TITLES;
    if (needle) {
      items = SAMPLE_TITLES.filter(
        (item) =>
          item.title.toLowerCase().includes(needle) || item.summary.toLowerCase().includes(needle),
      );
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items,
        returned: items.length,
        total_matched: items.length,
        total_library: SAMPLE_TITLES.length,
      }),
    });
  });

  await page.route("**/api/search/external**", async (route) => {
    onExternalHit?.();
    if (externalStatus !== 200) {
      await route.fulfill({
        status: externalStatus,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Search beyond unavailable" }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: externalItems,
        total: externalItems.length,
      }),
    });
  });

  await page.route("**/api/actions/propose", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        confirmation_token: "tok-search-1",
        status: "pending",
      }),
    });
  });

  await page.route("**/api/actions/confirm", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "executed",
      }),
    });
  });
}

test("idle state shows Ask Curator starters, genre chips, and persisted recent searches", async ({
  page,
}) => {
  await stubSearchShell(page);
  await stubSearchApis(page);

  await page.goto("/search");
  await expect(page.getByTestId("search-idle")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Ask Ada" })).toBeVisible();
  await expect(page.getByRole("link", { name: "A tight mystery under 100 minutes" })).toHaveAttribute(
    "href",
    /\/chat\?ask=/,
  );
  await expect(page.getByRole("link", { name: "Mystery", exact: true })).toHaveAttribute(
    "href",
    "/library?genre=Mystery",
  );

  // Run a search so it gets persisted to Recents, then clear and reload.
  const searchInput = page.getByRole("searchbox", { name: "Search titles, people, or a plot" });
  await searchInput.fill("harbor signal");
  await expect(page.getByTestId("search-top-match")).toBeVisible();

  await page.getByRole("button", { name: "Clear search" }).click();
  await expect(page.getByTestId("search-idle")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Recent" })).toBeVisible();
  await expect(page.getByRole("button", { name: "harbor signal", exact: true })).toBeVisible();

  // Reload to confirm persistence, then remove and verify Recents disappears.
  await page.reload();
  await expect(page.getByRole("button", { name: "harbor signal", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Remove harbor signal from recent searches" }).click();
  await expect(page.getByRole("heading", { name: "Recent" })).toHaveCount(0);
});

test("typing never auto-calls Search beyond, renders scopes, supports keyboard and Back", async ({
  page,
}) => {
  await stubSearchShell(page);
  let externalCalls = 0;
  await stubSearchApis(page, {
    onExternalHit: () => {
      externalCalls += 1;
    },
  });

  await page.goto("/search");
  const searchInput = page.getByRole("searchbox", { name: "Search titles, people, or a plot" });
  await expect(searchInput).toBeVisible();

  // Focus via `/` keyboard shortcut from body.
  await page.keyboard.press("/");
  await expect(searchInput).toBeFocused();

  await searchInput.fill("harbor signal");
  await expect(page.getByTestId("search-top-match")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Titles in your library" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Matches by plot" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Paper Lanterns/ })).toBeVisible();

  // Strictly on-demand: Search beyond must NOT have been called yet.
  expect(externalCalls).toBe(0);

  // Scope chips show non-empty scopes and filter sections cleanly.
  const tablist = page.getByRole("tablist", { name: "Result sections" });
  await expect(tablist.getByRole("tab", { name: /All/ })).toHaveAttribute("aria-selected", "true");
  await tablist.getByRole("tab", { name: /Plot/ }).click();
  await expect(page.getByTestId("search-top-match")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Matches by plot" })).toBeVisible();

  // Click Search beyond -> calls external endpoint once and acquires in-place.
  await tablist.getByRole("tab", { name: /All/ }).click();
  await page.getByRole("button", { name: "Search beyond →" }).click();
  await expect(page.getByRole("heading", { name: "Beyond your collection" })).toBeVisible();
  expect(externalCalls).toBe(1);
  await expect(page.getByText("Harbor of Echoes")).toBeVisible();
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByText("Added", { exact: true })).toBeVisible();

  // Second query -> Browser Back restores first query.
  await searchInput.fill("lantern");
  await expect(page).toHaveURL(/q=lantern/);
  await page.goBack();
  await expect(page).toHaveURL(/q=harbor/);
  await expect(searchInput).toHaveValue("harbor signal");

  // Typing after Back still searches, and keeps what is typed.
  await searchInput.press("End");
  await searchInput.pressSequentially(" x");
  await expect(page).toHaveURL(/q=harbor(\+|%20)signal(\+|%20)x/);
  await expect(searchInput).toHaveValue("harbor signal x");

  // Escape clears and keeps focus in input.
  await searchInput.focus();
  await page.keyboard.press("Escape");
  await expect(searchInput).toHaveValue("");
  await expect(searchInput).toBeFocused();
});

test("no-results state promotes Search beyond and offers Ask Curator; 503 degrades gracefully", async ({
  page,
}) => {
  await stubSearchShell(page);
  await stubSearchApis(page, { externalStatus: 503 });

  await page.goto("/search?q=unmatched%20film");
  await expect(page.getByTestId("search-empty")).toBeVisible();
  await expect(page.getByText(/Nothing in your library matches/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Ask Ada" })).toHaveAttribute(
    "href",
    /\/chat\?prefill=/,
  );

  // Clicking Search beyond on 503 shows the unavailable note once.
  await page.getByRole("button", { name: "Search beyond →" }).click();
  await expect(page.getByText(/couldn’t reach the wider catalogue|isn’t available/i)).toBeVisible();
});

/** Until the icon font is in, axe reads an icon's name as text on the button. */
async function iconsReady(page: Page) {
  await page.evaluate(async () => {
    await document.fonts.load('24px "Material Symbols Outlined"', "close");
    await document.fonts.ready;
  });
}

test("accessibility: desktop and phone pass axe WCAG 2.1 AA in both themes", async ({ page }) => {
  for (const theme of ["lights-down", "lights-up"] as const) {
    await stubSearchShell(page, theme);
    await stubSearchApis(page, { theme });

    // Desktop idle + results
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/search");
    await expect(page.getByTestId("search-idle")).toBeVisible();
    await iconsReady(page);
    const idleAudit = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    expect(idleAudit.violations, `Desktop idle violations (${theme})`).toEqual([]);

    await page.goto("/search?q=harbor%20signal");
    await expect(page.getByTestId("search-top-match")).toBeVisible();
    await iconsReady(page);
    const resultsAudit = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    expect(resultsAudit.violations, `Desktop results violations (${theme})`).toEqual([]);
  }

  // Phone viewport audit
  await stubSearchShell(page, "lights-down");
  await stubSearchApis(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/search?q=harbor%20signal");
  await expect(page.getByTestId("search-top-match")).toBeVisible();
  await iconsReady(page);
  const phoneAudit = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(phoneAudit.violations, "Phone results violations").toEqual([]);
});

test("a pause while typing never takes back a space or a letter", async ({ page }) => {
  await stubSearchShell(page);
  await stubSearchApis(page);
  await page.goto("/search");
  const searchInput = page.getByRole("searchbox", { name: "Search titles, people, or a plot" });
  await searchInput.click();
  // The search runs mid-phrase: the trimmed words go to the address bar, not the box.
  await searchInput.pressSequentially("paper ");
  await expect(page).toHaveURL(/q=paper$/);
  await page.waitForTimeout(100);
  await expect(searchInput).toHaveValue("paper ");
  await searchInput.pressSequentially("lanterns ");
  await expect(page).toHaveURL(/q=paper(\+|%20)lanterns$/);
  await page.waitForTimeout(100);
  await expect(searchInput).toHaveValue("paper lanterns ");
});
