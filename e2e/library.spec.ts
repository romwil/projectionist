import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// Library under "New look" (design/specs/library.md): browse-first, five tabs
// with counts, one filter row (without Quality/4K, deferred), watched filter,
// URL round-trip + Back button, owner-only More menu, phone filter sheet, axe.

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

type Viewer = { id: string; display_name: string; role: string };

const OWNER: Viewer = { id: "owner-1", display_name: "Owner", role: "owner" };
const MEMBER: Viewer = { id: "member-1", display_name: "Member", role: "member" };

const PLACEHOLDER_ITEMS = Array.from({ length: 18 }, (_, i) => {
  const n = i + 1;
  const isShow = n % 5 === 0;
  const watched = n === 3 || n === 10;
  const inProgress = n === 6;
  const hostile = n === 2;
  return {
    id: 1000 + n,
    rating_key: `rk-${n}`,
    title: hostile
      ? `<script>window.__xss=1</script> Placeholder Feature With An Extraordinarily Long Title Number ${n}`
      : `Placeholder ${isShow ? "Series" : "Feature"} ${n}`,
    year: 1940 + n * 3,
    media_type: isShow ? "show" : "movie",
    genres: n % 2 === 0 ? ["Noir", "Drama"] : ["Drama"],
    original_language: n % 3 === 0 ? "fr" : "en",
    view_count: watched ? 1 : 0,
    view_offset_ms: inProgress ? 36 * 60_000 : 0,
    runtime_minutes: 100,
    total_episode_count: isShow ? 10 : 0,
    unwatched_episode_count: isShow ? (watched ? 0 : inProgress ? 4 : 10) : null,
    tmdb_id: 9000 + n,
    poster_url: "",
    in_library: true,
    added_at: 1_700_000_000 - n * 3600,
  };
});

async function signIn(page: Page, viewer: Viewer) {
  await mockFeatures(page, {
    multi_user_enabled: true,
    live_channels_enabled: true,
    live_channels_ready: true,
  });
  await mockLiveChannelsHousehold(page);
  await mockAuthUser(page, viewer as never);
}

async function mockLibraryDataset(page: Page) {
  await page.route("**/api/library/aggregate**", async (route: Route) => {
    const url = new URL(route.request().url());
    const dim = url.searchParams.get("group_by") || url.searchParams.get("dimension") || "";
    if (dim === "genre") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ buckets: [{ genre: "Noir", count: 9 }, { genre: "Drama", count: 18 }, { genre: "Western", count: 0 }] }),
      });
      return;
    }
    if (dim === "decade") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ buckets: [{ decade_start: 1950, count: 6 }, { decade_start: 1960, count: 6 }] }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ buckets: [{ value: "en", count: 12 }, { value: "fr", count: 6 }] }),
    });
  });

  await page.route("**/api/library/query**", async (route: Route) => {
    const url = new URL(route.request().url());
    const mediaType = url.searchParams.get("media_type");
    const watchedOnly = url.searchParams.get("watched_only") === "true";
    const unwatchedOnly = url.searchParams.get("unwatched_only") === "true";
    const inProgressOnly = url.searchParams.get("in_progress_only") === "true";
    const genres = url.searchParams.get("genres");
    const yearFrom = Number(url.searchParams.get("year_from") || 0);
    const yearTo = Number(url.searchParams.get("year_to") || 0);
    const lang = url.searchParams.get("original_language");

    let items = [...PLACEHOLDER_ITEMS];
    if (mediaType) items = items.filter((item) => item.media_type === mediaType);
    if (watchedOnly) {
      items = items.filter((item) =>
        item.total_episode_count > 0 ? item.unwatched_episode_count === 0 : item.view_count > 0,
      );
    }
    if (unwatchedOnly) {
      items = items.filter((item) =>
        item.total_episode_count > 0
          ? item.unwatched_episode_count === item.total_episode_count
          : item.view_count === 0 && item.view_offset_ms === 0,
      );
    }
    if (inProgressOnly) {
      items = items.filter((item) =>
        item.total_episode_count > 0
          ? item.unwatched_episode_count !== null &&
            item.unwatched_episode_count > 0 &&
            item.unwatched_episode_count < item.total_episode_count
          : item.view_count === 0 && item.view_offset_ms > 0,
      );
    }
    if (genres) items = items.filter((item) => item.genres.includes(genres));
    if (yearFrom) items = items.filter((item) => item.year >= yearFrom);
    if (yearTo) items = items.filter((item) => item.year <= yearTo);
    if (lang) items = items.filter((item) => item.original_language === lang);

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total_matched: items.length,
        returned: items.length,
        offset: 0,
        has_more: false,
        items,
      }),
    });
  });

  await page.route("**/api/watchlist**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ count: 4, items: [] }),
    });
  });

  await page.route("**/api/lists**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ lists: [{ id: "list-1", name: "Shelf A" }], count: 2 }),
    });
  });

  await page.route("**/api/collections**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ collections: [], count: 7 }),
    });
  });

  await page.route("**/api/library/pages**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ pages: [], items: [{ id: "p-1", title: "Saved Note 1", created_at: 1_700_000_000 }], count: 1 }),
    });
  });
}

test.describe("Library", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockLibraryDataset(page);
  });

  test("desktop: browse-first, five tabs, watched/in-progress badges, URL round-trip and Back button", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/library");

    await expect(page.getByRole("heading", { level: 1, name: "Library" })).toBeVisible();
    const tabs = page.getByRole("tablist", { name: "Library sections" }).getByRole("tab");
    await expect(tabs).toHaveCount(5);
    await expect(tabs.nth(0)).toHaveAttribute("aria-selected", "true");
    await expect(tabs.nth(0)).toHaveText("Browse");
    await expect(tabs.nth(1)).toContainText("My list");
    await expect(tabs.nth(4)).toContainText("Saved");

    // No Quality (4K/HDR) dropdown (deferred by scope cut).
    await expect(page.getByLabel("Quality")).toHaveCount(0);

    // 18 items, watched badge and in-progress bar, hostile script string rendered as text only.
    await expect(page.getByRole("img", { name: "Watched" })).toHaveCount(2);
    await expect(page.getByRole("img", { name: "In progress" })).toHaveCount(1);
    const xss = await page.evaluate(() => (window as unknown as { __xss?: number }).__xss ?? 0);
    expect(xss).toBe(0);

    // Filter by Movies + Watched + Genre: Noir; URL updates and survives reload.
    await page.getByRole("radiogroup", { name: "Type" }).getByRole("radio", { name: "Movies" }).click();
    await expect(page).toHaveURL(/type=movie/);

    await page.getByRole("radiogroup", { name: "Watch status" }).getByRole("radio", { name: "Watched", exact: true }).click();
    await expect(page).toHaveURL(/watch=watched/);

    await page.getByLabel("Genre").selectOption("Noir");
    await expect(page).toHaveURL(/genre=Noir/);
    await expect(page.getByRole("button", { name: "Clear genre" })).toBeVisible();

    await page.reload();
    await expect(page.getByRole("radiogroup", { name: "Type" }).getByRole("radio", { name: "Movies" })).toHaveAttribute("aria-checked", "true");
    await expect(page.getByRole("radiogroup", { name: "Watch status" }).getByRole("radio", { name: "Watched", exact: true })).toHaveAttribute("aria-checked", "true");
    await expect(page.getByRole("button", { name: "Clear genre" })).toBeVisible();

    // Browser Back returns to the prior filter state (before Genre=Noir).
    await page.goBack();
    await expect(page).not.toHaveURL(/genre=Noir/);
    await expect(page).toHaveURL(/watch=watched/);

    // Empty filtered result shows message + Clear filters button.
    await page.getByLabel("Genre").selectOption("Western");
    await expect(page.getByText("No movies match these filters.")).toBeVisible();
    await page.getByRole("button", { name: "Clear filters" }).click();
    await expect(page.getByRole("img", { name: "Watched" })).toHaveCount(2);
  });

  test("old deep links (?tab=watchlist, /library/saved) still work", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/library?tab=watchlist");
    await expect(page.getByRole("tab", { name: /My list/ })).toHaveAttribute("aria-selected", "true");

    await page.goto("/library/saved");
    await expect(page.getByLabel("Search saved responses")).toBeVisible();
  });

  test("owner reaches table view, visible columns and export; member never sees them", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/library");

    const more = page.getByRole("button", { name: "More" });
    await more.click();
    await expect(page.getByRole("menuitem", { name: "Table view" })).toBeVisible();
    await expect(page.getByRole("menuitem", { name: "Export" })).toBeVisible();

    // Escape closes menu and returns focus to the trigger.
    await page.keyboard.press("Escape");
    await expect(page.getByRole("menu")).toHaveCount(0);
    await expect(more).toBeFocused();

    await more.click();
    await page.getByRole("menuitem", { name: "Table view" }).click();
    await expect(page.getByRole("table", { name: "Titles" })).toBeVisible();

    // Visible columns control available inside More menu when Table view is active.
    await more.click();
    await expect(page.getByRole("group", { name: "Visible columns" })).toBeVisible();

    // Member never sees More menu and ?view=table still renders the grid.
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await mockCuratorApis(page);
    await mockLibraryDataset(page);
    await signIn(page, MEMBER);
    await page.goto("/library?view=table");
    await expect(page.getByRole("button", { name: "More" })).toHaveCount(0);
    await expect(page.getByRole("table", { name: "Titles" })).toHaveCount(0);
  });

  test("keyboard navigation on tabs and radiogroups; phone filter sheet traps focus and closes on Esc", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/library");

    const browseTab = page.getByRole("tab", { name: "Browse" });
    await browseTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: /My list/ })).toBeFocused();
    await expect(page.getByRole("tab", { name: /My list/ })).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Home");
    await expect(browseTab).toBeFocused();

    const allRadio = page.getByRole("radiogroup", { name: "Type" }).getByRole("radio", { name: "All" });
    await allRadio.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("radiogroup", { name: "Type" }).getByRole("radio", { name: "Movies" })).toHaveAttribute("aria-checked", "true");

    // Phone viewport: Type + Filters button, bottom sheet traps focus and closes on Esc.
    await page.setViewportSize(PHONE);
    await page.goto("/library?type=movie&genre=Noir&watch=unwatched");
    const filtersBtn = page.getByRole("button", { name: /Filters · 2/ });
    await expect(filtersBtn).toBeVisible();
    await filtersBtn.click();

    const dialog = page.getByRole("dialog", { name: "Filters" });
    await expect(dialog).toBeVisible();
    await page.keyboard.press("Tab");
    const focusedInside = await page.evaluate(() =>
      Boolean(document.activeElement?.closest("[role='dialog']")),
    );
    expect(focusedInside).toBe(true);

    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(filtersBtn).toBeFocused();
  });

  test("owner can select a title, turn on Manage, and open delete; member never sees Manage", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/library");
    await expect(page.getByRole("heading", { level: 1, name: "Library" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Select page" })).toBeVisible();

    await page.getByRole("checkbox", { name: "Select Placeholder Feature 1", exact: true }).check();
    await expect(page.getByTestId("library-selection-summary")).toContainText("1 selected");
    await expect(page.getByRole("button", { name: "Delete" })).toHaveCount(0);

    await page.getByRole("button", { name: "Manage" }).click();
    await page.getByRole("button", { name: "Delete" }).click();
    await expect(page.getByTestId("bulk-library-delete-dialog")).toBeVisible();
    await expect(page.getByTestId("bulk-library-delete-titles")).toContainText("Placeholder Feature 1");
    await page.getByTestId("bulk-library-delete-cancel").click();
    await expect(page.getByTestId("bulk-library-delete-dialog")).toHaveCount(0);

    await page.getByRole("button", { name: "More" }).click();
    await page.getByRole("menuitem", { name: "Table view" }).click();
    await expect(page.getByRole("table", { name: "Titles" })).toBeVisible();
    await expect(page.getByTestId("library-selection-summary")).toContainText("1 selected");
    await expect(page.getByRole("checkbox", { name: "Select Placeholder Feature 1", exact: true })).toBeChecked();

    await page.unrouteAll({ behavior: "ignoreErrors" });
    await mockCuratorApis(page);
    await mockLibraryDataset(page);
    await signIn(page, MEMBER);
    await page.goto("/library");
    await expect(page.getByRole("button", { name: "Select page" })).toBeVisible();
    await page.getByRole("checkbox", { name: "Select Placeholder Feature 1", exact: true }).check();
    await expect(page.getByTestId("library-selection-summary")).toContainText("1 selected");
    await expect(page.getByRole("button", { name: "Manage" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Delete" })).toHaveCount(0);
  });

  test("desktop and phone have no serious or critical axe violations", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/library");
    await expect(page.getByRole("img", { name: "Watched" })).toHaveCount(2);

    const desktopResults = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    const desktopSerious = desktopResults.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(desktopSerious, JSON.stringify(desktopSerious.map((v) => [v.id, v.nodes.map((n) => n.target)]), null, 2)).toEqual([]);

    await page.setViewportSize(PHONE);
    await page.goto("/library");
    await expect(page.getByRole("button", { name: "Filters" })).toBeVisible();
    const phoneResults = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    const phoneSerious = phoneResults.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(phoneSerious, JSON.stringify(phoneSerious.map((v) => [v.id, v.nodes.map((n) => n.target)]), null, 2)).toEqual([]);
  });
});

test("the page paints the last known list at once, then refreshes it", async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);
  await signIn(page, OWNER);
  await mockLibraryDataset(page);
  await page.goto("/library");
  const grid = page.getByTestId("library-grid");
  await expect(grid).toContainText("Placeholder Feature 1");

  // Next visit: the server is slow and has one new title.
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/api/library/query**", async (route) => {
    await held;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [{ ...PLACEHOLDER_ITEMS[0], id: 1, rating_key: "rk-new", title: "Placeholder Arrival" }],
        total_matched: 1,
        has_more: false,
      }),
    });
  });
  await page.reload();
  await expect(grid).toContainText("Placeholder Feature 1");
  release();
  await expect(grid).toContainText("Placeholder Arrival");
});

test("Library card menu saves More like this and Not for me", async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockLibraryDataset(page);
  await page.setViewportSize(DESKTOP);
  await signIn(page, MEMBER);
  await page.goto("/library");
  await expect(page.getByTestId("library-grid")).toContainText("Placeholder Feature 1");
  let saved: Record<string, unknown> | null = null;
  await page.route("**/api/preferences", async (route) => {
    saved = (route.request().postDataJSON() || {}) as Record<string, unknown>;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: true }),
    });
  });
  await page.getByRole("button", { name: "Actions for Placeholder Feature 1", exact: true }).click();
  await page.getByTestId("poster-action-more-like").click();
  await expect(page.getByTestId("poster-action-flash")).toContainText("more like this");
  expect(saved?.signal_type).toBe("positive");
  expect(saved?.text).toBe("Placeholder Feature 1");
  await page.getByRole("button", { name: "Actions for Placeholder Feature 1", exact: true }).click();
  await page.getByTestId("poster-action-not-for-me").click();
  await expect(page.getByTestId("poster-action-flash")).toContainText("leave this one off Explore");
  await expect(page.getByTestId("library-grid")).toContainText("Placeholder Feature 1");
});
