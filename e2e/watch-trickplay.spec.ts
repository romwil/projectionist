import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Watch Item 11 Part 7 — Scrubber thumbnails (trickplay):
 *  - Sprite mode: hovering the Watch scrubber displays the sprite thumbnail above the timestamp
 *  - BIF/frame mode: hovering displays the frame <img> above the timestamp
 *  - Unavailable fallback: shows timestamp only with no spinner when thumbs are unavailable
 *  - Admin → Library knowledge: shows scrubber thumbnail coverage + disk size and persists toggle
 */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

// 1x1 valid PNG data returned as mocked thumbnail image bytes.
const TINY_PNG_BASE64 =
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2dIAAAAASUVORK5CYII=";
const TINY_PNG = Buffer.from(TINY_PNG_BASE64, "base64");

type ThumbsStubMode = "sprite" | "bif" | "unavailable";

async function stubWatchTrickplay(page: Page, mode: ThumbsStubMode) {
  resetMockCertifications();
  await mockCuratorApis(page);

  const user = {
    id: "u-owner",
    display_name: "Owner",
    role: "owner",
    ui_theme: "lights_down",
  };

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
        user,
        capabilities: { rooms: false, session_object: false },
      }),
    }),
  );
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: true, multi_user_enabled: true, user }),
    }),
  );
  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        preferred_languages: ["en"],
        title_language: "en",
        household_language: "en",
        streams: [],
      }),
    }),
  );
  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "sess-tp-1",
          rating_key: "rk-sample",
          title: "Sample Feature",
          media_type: "movie",
          year: 2022,
          duration_ms: 1_200_000,
          stream_url: "/api/library/playback/sess-tp-1/stream/index.m3u8",
          engine: false,
          subtitle_streams: [],
        }),
      });
    }
    if (url.pathname.endsWith(".m3u8")) {
      return route.fulfill({
        status: 200,
        contentType: "application/vnd.apple.mpegurl",
        body: FIXTURE_M3U8,
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: true }),
    });
  });

  await page.route("**/api/playback/*/thumbs**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.endsWith(".jpg")) {
      return route.fulfill({
        status: 200,
        contentType: "image/png",
        body: TINY_PNG,
      });
    }
    if (mode === "sprite") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          kind: "sprite",
          mode: "sprite",
          interval_ms: 10000,
          count: 120,
          width: 240,
          height: 135,
          cols: 10,
          rows: 10,
          sheet_count: 2,
          frames_per_sheet: 100,
          sheet_url_template: "/api/playback/sess-tp-1/thumbs/sheet/{s}.jpg",
        }),
      });
    }
    if (mode === "bif") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          available: true,
          kind: "bif",
          mode: "frames",
          interval_ms: 10000,
          count: 120,
          width: 240,
          height: 135,
          frame_url_template: "/api/playback/sess-tp-1/thumbs/{n}.jpg",
        }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ available: false }),
    });
  });
}

async function hoverScrubberMidpoint(page: Page) {
  const scrubber = page.locator(".pl-scrub");
  await expect(scrubber).toBeVisible({ timeout: 10_000 });
  const box = await scrubber.boundingBox();
  expect(box).not.toBeNull();
  await page.mouse.move(box!.x + box!.width * 0.5, box!.y + box!.height * 0.5);
}

test("Watch scrubber hover shows sprite thumbnail above timestamp", async ({ page }) => {
  await stubWatchTrickplay(page, "sprite");
  await page.goto("/watch/rk-sample");

  await hoverScrubberMidpoint(page);
  const tip = page.getByTestId("pl-scrub-tip");
  await expect(tip).toBeVisible();
  const thumb = page.getByTestId("pl-scrub-thumb");
  await expect(thumb).toBeVisible();
  await expect(thumb).toHaveAttribute("data-trickplay-mode", "sprite");
  await expect(page.getByTestId("pl-scrub-time")).toHaveText("10:00");
});

test("Watch scrubber hover shows BIF frame image above timestamp", async ({ page }) => {
  await stubWatchTrickplay(page, "bif");
  await page.goto("/watch/rk-sample");

  await hoverScrubberMidpoint(page);
  const thumb = page.getByTestId("pl-scrub-thumb");
  await expect(thumb).toBeVisible();
  await expect(thumb).toHaveAttribute("data-trickplay-mode", "frames");
  await expect(thumb).toHaveAttribute("src", /\/api\/playback\/sess-tp-1\/thumbs\/\d+\.jpg$/);
  await expect(page.getByTestId("pl-scrub-time")).toHaveText("10:00");
});

test("Watch scrubber hover falls back to time-only with no spinner when unavailable", async ({ page }) => {
  await stubWatchTrickplay(page, "unavailable");
  await page.goto("/watch/rk-sample");

  await hoverScrubberMidpoint(page);
  const tip = page.getByTestId("pl-scrub-tip");
  await expect(tip).toBeVisible();
  await expect(page.getByTestId("pl-scrub-time")).toHaveText("10:00");
  await expect(page.getByTestId("pl-scrub-thumb")).toHaveCount(0);
  await expect(tip.locator("[role='progressbar'], .spinner, .loading")).toHaveCount(0);
});

test("Admin Library knowledge shows trickplay coverage and toggles background job", async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);

  const owner = {
    id: "u-owner",
    display_name: "Owner",
    role: "owner",
    ui_theme: "lights_down",
  };

  let trickplayEnabled = true;

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
        user: owner,
        capabilities: { rooms: false, session_object: false },
      }),
    }),
  );
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: true, multi_user_enabled: true, user: owner }),
    }),
  );
  await page.route("**/api/admin/knowledge-ops/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], series: [], registry: {}, top_unresolved_facets: [] }),
    }),
  );
  await page.route("**/api/admin/knowledge-ops/summary", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        pending_facet_candidates: 0,
        pending_all_augmentations: 0,
        signals_7d: 0,
        signals_30d: 0,
        approve_rate_30d: null,
        reject_rate_30d: null,
        funnel: {},
        coverage: {},
        trickplay: {
          enabled: trickplayEnabled,
          total_titles: 40,
          covered_titles: 12,
          coverage_pct: 30.0,
          bif_count: 8,
          sprite_count: 4,
          total_bytes: 15 * 1024 * 1024,
          queued_count: 2,
        },
      }),
    }),
  );
  await page.route("**/api/admin/knowledge-ops/trickplay", async (route) => {
    const req = route.request();
    if (req.method() === "PUT") {
      const payload = JSON.parse(req.postData() || "{}");
      trickplayEnabled = Boolean(payload.enabled);
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        enabled: trickplayEnabled,
        total_titles: 40,
        covered_titles: 12,
        coverage_pct: 30.0,
        bif_count: 8,
        sprite_count: 4,
        total_bytes: 15 * 1024 * 1024,
        queued_count: 2,
      }),
    });
  });
  await page.route("**/api/admin/staged-augmentations**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], total: 0 }),
    }),
  );

  await page.goto("/admin/taxonomy");
  await expect(page.getByTestId("knowledge-ops-trickplay-panel")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId("knowledge-ops-trickplay-coverage")).toContainText("12 of 40 titles");
  await expect(page.getByTestId("knowledge-ops-trickplay-coverage")).toContainText("15 MB on disk");

  const toggle = page.locator("#knowledge-ops-trickplay-switch");
  await expect(toggle).toBeChecked();
  await page.getByTestId("knowledge-ops-trickplay-toggle").locator("label").click();
  await expect(toggle).not.toBeChecked();
  expect(trickplayEnabled).toBe(false);
});
