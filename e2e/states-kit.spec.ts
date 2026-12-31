import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const OWNER = { id: "owner-1", display_name: "Owner", role: "owner" };
const MEMBER = { id: "member-1", display_name: "Member", role: "member" };

const PLACEHOLDER_ITEMS = Array.from({ length: 8 }, (_, i) => ({
  id: 2000 + i,
  rating_key: `rk-kit-${i + 1}`,
  title: `Placeholder Feature ${i + 1}`,
  year: 1990 + i,
  media_type: "movie",
  genres: ["Drama"],
  view_count: 0,
  view_offset_ms: 0,
  runtime_minutes: 100,
  tmdb_id: 9200 + i,
  poster_url: "",
  in_library: true,
}));

async function signIn(page: Page, viewer: typeof OWNER) {
  await mockFeatures(page, {
    multi_user_enabled: true,
    live_channels_enabled: true,
    live_channels_ready: true,
  });
  await mockLiveChannelsHousehold(page);
  await mockAuthUser(page, viewer as never);
}

async function mockLibraryOk(page: Page) {
  await page.route("**/api/library/query**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total_matched: PLACEHOLDER_ITEMS.length,
        returned: PLACEHOLDER_ITEMS.length,
        offset: 0,
        has_more: false,
        items: PLACEHOLDER_ITEMS,
      }),
    });
  });
  await page.route("**/api/library/aggregate**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ buckets: [] }),
    });
  });
}

test.describe("States kit", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("a slow library load shows a card skeleton, then the titles", async ({ page }) => {
    await signIn(page, OWNER);
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/library/query**", async (route: Route) => {
      await held;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_matched: PLACEHOLDER_ITEMS.length,
          returned: PLACEHOLDER_ITEMS.length,
          offset: 0,
          has_more: false,
          items: PLACEHOLDER_ITEMS,
        }),
      });
    });
    await page.route("**/api/library/aggregate**", async (route: Route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ buckets: [] }) });
    });
    await page.goto("/library");
    await expect(page.getByTestId("library-skeleton")).toBeVisible({ timeout: 5_000 });
    await expect(page.getByTestId("library-skeleton-cards").locator(".pj-skel--card").first()).toBeVisible();
    release();
    await expect(page.getByTestId("library-grid")).toBeVisible();
    await expect(page.getByTestId("library-skeleton")).toHaveCount(0);
  });

  test("a failed library part shows one box, and Try again reloads", async ({ page }) => {
    await signIn(page, OWNER);
    let fail = true;
    await page.route("**/api/library/query**", async (route: Route) => {
      if (fail) {
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ detail: "The library did not load." }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_matched: PLACEHOLDER_ITEMS.length,
          returned: PLACEHOLDER_ITEMS.length,
          offset: 0,
          has_more: false,
          items: PLACEHOLDER_ITEMS,
        }),
      });
    });
    await page.route("**/api/library/aggregate**", async (route: Route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ buckets: [] }) });
    });
    await page.goto("/library");
    await expect(page.getByTestId("library-error")).toBeVisible();
    await expect(page.getByTestId("library-error")).toHaveCount(1);
    fail = false;
    await page.getByTestId("library-error-retry").click();
    await expect(page.getByTestId("library-grid")).toBeVisible();
    await expect(page.getByTestId("library-error")).toHaveCount(0);
  });

  test("owners see Details on a failed part; members do not", async ({ page }) => {
    await signIn(page, OWNER);
    await page.route("**/api/library/query**", async (route: Route) => {
      await route.fulfill({
        status: 500,
        contentType: "application/json",
        body: JSON.stringify({ detail: "The library did not load." }),
      });
    });
    await page.route("**/api/library/aggregate**", async (route: Route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ buckets: [] }) });
    });
    await page.goto("/library");
    await expect(page.getByTestId("library-error-details")).toBeVisible();

    await signIn(page, MEMBER);
    await page.goto("/library");
    await expect(page.getByTestId("library-error")).toBeVisible();
    await expect(page.getByTestId("library-error-details")).toHaveCount(0);
  });

  test("Lights Up still shows the library skeleton on paper", async ({ page }) => {
    await page.addInitScript(() => {
      window.localStorage.setItem("projectionist.ui_theme", "lights_up");
    });
    await signIn(page, MEMBER);
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/library/query**", async (route: Route) => {
      await held;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_matched: PLACEHOLDER_ITEMS.length,
          returned: PLACEHOLDER_ITEMS.length,
          offset: 0,
          has_more: false,
          items: PLACEHOLDER_ITEMS,
        }),
      });
    });
    await page.route("**/api/library/aggregate**", async (route: Route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ buckets: [] }) });
    });
    await page.goto("/library");
    await expect(page.locator("html")).toHaveAttribute("data-theme", "lights-up");
    await expect(page.getByTestId("library-skeleton")).toBeVisible({ timeout: 5_000 });
    release();
    await expect(page.getByTestId("library-grid")).toBeVisible();
  });

  test("Reduce Motion keeps the skeleton still", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await signIn(page, MEMBER);
    await mockLibraryOk(page);
    let release: () => void = () => {};
    const held = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.unroute("**/api/library/query**");
    await page.route("**/api/library/query**", async (route: Route) => {
      await held;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total_matched: PLACEHOLDER_ITEMS.length,
          returned: PLACEHOLDER_ITEMS.length,
          offset: 0,
          has_more: false,
          items: PLACEHOLDER_ITEMS,
        }),
      });
    });
    await page.goto("/library");
    const block = page.getByTestId("library-skeleton-cards");
    await expect(block).toBeVisible({ timeout: 5_000 });
    await expect(block).toHaveClass(/is-still/);
    release();
  });

  test("a failed related rail shows one box, and Try again reloads", async ({ page }) => {
    await signIn(page, OWNER);
    let fail = true;
    await page.route("**/api/title/movie/90101/relations**", async (route: Route) => {
      if (fail) {
        await route.fulfill({
          status: 500,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Related titles didn't load." }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            {
              relation: "neighbor",
              why: "shared tide charts",
              peer: {
                media_type: "movie",
                title: "Placeholder Feature 2",
                year: 1991,
                tmdb_id: 9202,
                poster_url: "",
                in_library: true,
              },
            },
          ],
        }),
      });
    });
    await page.route("**/api/title/movie/90101**", async (route: Route) => {
      if (route.request().url().includes("/relations")) {
        await route.fallback();
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Placeholder Feature 1",
          year: 1990,
          tmdb_id: 90101,
          rating_key: "rk-kit-title",
          in_library: true,
          poster_url: "",
          overview: "A placeholder film used only in mocked tests.",
          genres: ["Drama"],
        }),
      });
    });
    await page.goto("/title/movie/90101");
    await expect(page.getByTestId("title-detail-page")).toBeVisible();
    await expect(page.getByTestId("td-rails-failed-box")).toBeVisible();
    await expect(page.getByTestId("td-rails-failed-box")).toHaveCount(1);
    fail = false;
    await page.getByTestId("td-rails-failed-box-retry").click();
    await expect(page.getByTestId("td-rails")).toBeVisible();
    await expect(page.getByTestId("td-rails-failed-box")).toHaveCount(0);
  });
});
