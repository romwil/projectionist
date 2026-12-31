import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

const SAMPLE_POSTER =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="450"><rect width="300" height="450" fill="#2b2620"/></svg>',
  );

const SAMPLE_BACKDROP =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720"><rect width="1280" height="720" fill="#3c2f1f"/></svg>',
  );

function pick(title: string, key: string, extra: Record<string, unknown> = {}) {
  return {
    id: key,
    rating_key: key,
    media_type: "movie",
    title,
    year: 2019,
    poster_url: SAMPLE_POSTER,
    backdrop_url: SAMPLE_BACKDROP,
    in_library: true,
    ...extra,
  };
}

function tonightItem(title: string, key: string, extra: Record<string, unknown> = {}) {
  const item = pick(title, key, extra);
  return {
    item,
    reason: { sentence: `A quiet evening with ${title}.`, seed_title: "Harbor Watch" },
    backdrop_url: item.backdrop_url,
    poster_url: item.poster_url,
    accent: "#3a2a1c",
  };
}

function hubWithTonight(items: ReturnType<typeof tonightItem>[], mode = "curated") {
  return {
    feed: "explore-hub",
    generated_at: 1700000000,
    cached: false,
    curator: { name: "The Professor", accent: "#E5A00D", initial: "T" },
    tonight: { mode, items },
    rails: {
      continue_watching: { items: [] },
      recently_added_episodes: { items: [] },
      recently_added: { items: [pick("Amber Meridian", "rk-new-m1")] },
      recent_releases: { items: [] },
      for_you: { items: items.map((entry) => entry.item) },
      seasonal_spotlight: { items: [] },
      revisit_these: { items: [] },
      on_this_day: { items: [] },
      afterglow: { items: [] },
      unfinished: { items: [] },
    },
    overview: {},
    health: {},
  };
}

async function mockExplore(page: Page, payload: Record<string, unknown>) {
  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user: { id: "member-42", display_name: "Household Member", role: "member" },
        features: { llm_configured: true },
      }),
    });
  });
  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { llm_configured: true },
        user: { id: "member-42", display_name: "Household Member", role: "member" },
        capabilities: {},
      }),
    });
  });
  await page.route("**/api/library/feeds/hub**", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) });
  });
  await page.route("**/api/library/feeds/pick-for-me**", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) });
  });
  await page.route("**/api/library/feeds/new-episodes**", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [] }) });
  });
  await page.route("**/api/live-channels/on-now**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ enabled: false, ready: false, channels: [] }),
    });
  });
}

const TWO = [
  tonightItem("Quiet Pier", "rk-fy-1"),
  tonightItem("Lantern District", "rk-fy-2"),
];

test.describe("Explore hero: Tonight's programme", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("reads hub.tonight order, cycles, and Play follows the visible pick", async ({ page }) => {
    await page.clock.install();
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockExplore(page, hubWithTonight(TWO));
    await page.goto("/explore");
    await expect(page.getByTestId("ex-hero")).toHaveAttribute("aria-label", "Tonight's programme");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await expect(page.getByTestId("ex-hero-play")).toHaveAttribute("href", /rk-fy-1/);
    await page.clock.runFor(8200);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Lantern District");
    await expect(page.getByTestId("ex-hero-play")).toHaveAttribute("href", /rk-fy-2/);
  });

  test("pauses on hover, focus, hidden tab, and the pause button", async ({ page }) => {
    await page.clock.install();
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockExplore(page, hubWithTonight(TWO));
    await page.goto("/explore");
    const hero = page.getByTestId("ex-hero");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");

    await hero.hover();
    await page.clock.runFor(9000);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await page.mouse.move(0, 0);

    await page.getByTestId("ex-hero-pause").focus();
    await page.clock.runFor(9000);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await page.getByTestId("ex-hero-title").click();

    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => true });
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        get: () => "hidden",
      });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await page.clock.runFor(9000);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, get: () => false });
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        get: () => "visible",
      });
      document.dispatchEvent(new Event("visibilitychange"));
    });

    await page.getByTestId("ex-hero-pause").click();
    await page.mouse.move(0, 0);
    await page.getByTestId("ex-hero-title").click();
    await page.clock.runFor(9000);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
  });

  test("the Tonight strip jumps to a pick", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockExplore(page, hubWithTonight(TWO));
    await page.goto("/explore");
    await page.getByTestId("ex-hero-thumb-1").click();
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Lantern District");
    await expect(page.getByTestId("ex-hero-play")).toHaveAttribute("href", /rk-fy-2/);
  });

  for (const width of [1440, 1100]) {
    test(`six picks stay inside the Tonight panel at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      const six = Array.from({ length: 6 }, (_, i) => tonightItem(`Sample ${i + 1}`, `rk-six-${i}`));
      await mockExplore(page, hubWithTonight(six));
      await page.goto("/explore");
      const strip = await page.getByTestId("ex-hero-strip").boundingBox();
      for (const slot of [0, 5]) {
        const thumb = await page.getByTestId(`ex-hero-thumb-${slot}`).boundingBox();
        expect(thumb!.x).toBeGreaterThanOrEqual(strip!.x);
        expect(thumb!.x + thumb!.width).toBeLessThanOrEqual(strip!.x + strip!.width);
      }
    });
  }

  test("one pick hides the strip, bar, and cycle", async ({ page }) => {
    await page.clock.install();
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockExplore(page, hubWithTonight([tonightItem("Quiet Pier", "rk-fy-1")]));
    await page.goto("/explore");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await expect(page.getByTestId("ex-hero-strip")).toHaveCount(0);
    await expect(page.getByTestId("ex-hero-segments")).toHaveCount(0);
    await expect(page.getByTestId("ex-hero-pause")).toHaveCount(0);
    await page.clock.runFor(9000);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
  });

  test("missing art keeps a filled hero, never a blank box", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockExplore(
      page,
      hubWithTonight([
        tonightItem("Quiet Pier", "rk-fy-1", { poster_url: "", backdrop_url: "" }),
        tonightItem("Lantern District", "rk-fy-2"),
      ]),
    );
    await page.goto("/explore");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await expect(page.locator(".ex-hero-fallback")).toBeVisible();
  });

  test("Reduce Motion stays still on the first pick", async ({ page }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.clock.install();
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockExplore(page, hubWithTonight(TWO));
    await page.goto("/explore");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await expect(page.getByTestId("ex-hero-segments")).toHaveCount(0);
    await page.clock.runFor(9000);
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
    await page.getByTestId("ex-hero-next").click();
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Lantern District");
  });

  test("falls back to the local chooser when hub.tonight is missing", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const payload = hubWithTonight(TWO);
    delete (payload as { tonight?: unknown }).tonight;
    await mockExplore(page, payload);
    await page.goto("/explore");
    await expect(page.getByTestId("ex-hero-title")).toHaveText("Quiet Pier");
  });
});
