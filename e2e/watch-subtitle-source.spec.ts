import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Watch Item 11 Part 2 — Where a subtitle track came from:
 *  - Audio & subtitles panel right-column labels:
 *    - embedded → "In the file"
 *    - sidecar → "Next to the file"
 *    - opensubtitles → "OpenSubtitles"
 *    - opensubtitles + hash_match → "OpenSubtitles · Matched to your file"
 *    - plex → "Plex"
 *    - fps_adjusted → subtle secondary note ("Adjusted for 25 fps")
 *  - WCAG 2 A/AA axe-core audit in lights_down and lights_up
 */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

const FIXTURE_VTT = `WEBVTT

00:00:01.000 --> 00:00:05.000
Sample caption line
`;

async function stubWatchWithSubtitleSources(
  page: Page,
  theme: "lights_down" | "lights_up" = "lights_down",
) {
  resetMockCertifications();
  await mockCuratorApis(page);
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
  await page.route("**/api/library/items/*/subtitles", (route) => {
    const url = new URL(route.request().url());
    const match = url.pathname.match(/\/api\/library\/items\/([^/]+)\/subtitles$/);
    const key = match ? match[1] : "rk-watch";
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        preferred_languages: ["en"],
        title_language: "en",
        household_language: "en",
        streams: [
          {
            id: "101",
            label: "English (SDH)",
            language: "English",
            language_code: "eng",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/101/file`,
            renderable: true,
            source: "embedded",
            hash_match: false,
            fps_adjusted: null,
          },
          {
            id: "102",
            label: "English",
            language: "English",
            language_code: "eng",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/102/file`,
            renderable: true,
            source: "sidecar",
            hash_match: false,
            fps_adjusted: null,
          },
          {
            id: "cached-es",
            label: "Spanish",
            language: "Spanish",
            language_code: "es",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/cached-es/file`,
            renderable: true,
            source: "opensubtitles",
            hash_match: true,
            fps_adjusted: null,
          },
          {
            id: "104",
            label: "French",
            language: "French",
            language_code: "fra",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/104/file`,
            renderable: true,
            source: "opensubtitles",
            hash_match: false,
            fps_adjusted: 25,
          },
          {
            id: "105",
            label: "German",
            language: "German",
            language_code: "deu",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/105/file`,
            renderable: true,
            source: "plex",
            hash_match: false,
            fps_adjusted: null,
          },
        ],
      }),
    });
  });
  await page.route("**/api/library/items/*/subtitles/*/file", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/vtt; charset=utf-8",
      body: FIXTURE_VTT,
    }),
  );
  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "sess-rk-watch",
          stream_url: "/api/library/playback/sess-rk-watch/index.m3u8",
          duration_ms: 3_600_000,
          view_offset_ms: 0,
          title: "[Movie title]",
          year: 1949,
          show_title: "",
          season: null,
          episode: null,
          media_type: "movie",
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: "rk-watch",
          plex_watch_url: "",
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
    if (url.pathname.endsWith(".ts")) {
      await route.fulfill({ status: 200, contentType: "video/mp2t", body: Buffer.alloc(16) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
  });
}

test.describe("Watch — subtitle track source provenance", () => {
  test("displays right-column provenance labels for embedded, sidecar, OpenSubtitles, hash_match, Plex, and fps_adjusted", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 810 });
    await stubWatchWithSubtitleSources(page, "lights_down");
    await page.goto("/watch/rk-watch");

    await expect(page.getByTestId("library-player")).toBeVisible();
    await page.getByTestId("library-cc").click();
    const panel = page.getByTestId("library-cc-picker");
    await expect(panel).toBeVisible();

    const tracks = panel.getByTestId("library-cc-picker-track");
    await expect(tracks).toHaveCount(5);

    await expect(tracks.nth(0)).toContainText("English (SDH)");
    await expect(tracks.nth(0).getByTestId("pl-row-source")).toHaveText("In the file");

    await expect(tracks.nth(1)).toContainText("English");
    await expect(tracks.nth(1).getByTestId("pl-row-source")).toHaveText("Next to the file");

    await expect(tracks.nth(2)).toContainText("Spanish");
    await expect(tracks.nth(2).getByTestId("pl-row-source")).toContainText("OpenSubtitles");
    await expect(tracks.nth(2).getByTestId("pl-row-source")).toContainText("Matched to your file");

    await expect(tracks.nth(3)).toContainText("French");
    await expect(tracks.nth(3).getByTestId("pl-row-source")).toContainText("OpenSubtitles");
    await expect(tracks.nth(3).getByTestId("pl-row-source")).toContainText("Adjusted for 25 fps");

    await expect(tracks.nth(4)).toContainText("German");
    await expect(tracks.nth(4).getByTestId("pl-row-source")).toHaveText("Plex");
  });

  test("a track inside a large file says it is being read, then loads", async ({ page }) => {
    await stubWatchWithSubtitleSources(page, "lights_down");
    let reading = true;
    let asked = 0;
    await page.route("**/api/library/items/*/subtitles/101/file", (route) => {
      asked += 1;
      return reading
        ? route.fulfill({ status: 202, headers: { "Retry-After": "1" } })
        : route.fulfill({ contentType: "text/vtt; charset=utf-8", body: FIXTURE_VTT });
    });
    await page.goto("/watch/rk-watch");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await page.getByTestId("library-cc").click();
    const panel = page.getByTestId("library-cc-picker");
    await panel.getByTestId("library-cc-picker-track").first().click();

    const note = panel.getByTestId("library-cc-picker-preparing");
    await expect(note).toContainText("from the video file");
    await expect.poll(() => asked).toBeGreaterThan(1);
    reading = false;
    await expect(note).toHaveCount(0);
    await expect(panel.getByRole("alert")).toHaveCount(0);

    // Loaded, so the player stops asking.
    const total = asked;
    await page.waitForTimeout(1_500);
    expect(asked).toBe(total);
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`Audio & subtitles panel with provenance labels passes WCAG 2 A/AA in ${theme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: 1440, height: 810 });
      await stubWatchWithSubtitleSources(page, theme);
      await page.goto("/watch/rk-watch");

      await expect(page.getByTestId("library-player")).toBeVisible();
      await page.getByTestId("library-cc").click();
      await expect(page.getByTestId("library-cc-picker")).toBeVisible();
      await expect(page.getByTestId("library-cc-picker-track").first()).toContainText("In the file");

      const audit = await new AxeBuilder({ page })
        .include("[data-testid='library-cc-picker']")
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      expect(audit.violations, JSON.stringify(audit.violations, null, 2)).toEqual([]);
    });
  }
});
