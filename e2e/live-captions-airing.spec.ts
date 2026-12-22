/** Live captions belong to the title on screen, not the programme that just ended. */
import { expect, test } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

test("captions for the programme that just ended are never loaded", async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
  const now = Math.floor(Date.now() / 1000);
  const airing = {
    title: "Second Feature",
    media_type: "movie",
    plex_rating_key: "202",
    start: now - 30,
    stop: now + 5400,
    duration_seconds: 5430,
  };
  const channel = { id: "ch-1", name: "Matinee", number: 101, now: airing, next: null, programs: [airing] };
  await mockLiveChannelsHousehold(page, { channels: [channel] });
  // The shared guide mock leaves out rating keys; the real guide has them.
  await page.route("**/api/live-channels/guide**", (route) =>
    route.fulfill({ json: { enabled: true, ready: true, reason: "", count: 1, channels: [channel] } }),
  );

  // The first answer still names the film that ended.
  let asked = 0;
  await page.route("**/api/live-channels/channels/ch-1/subtitles", async (route) => {
    asked += 1;
    const key = asked === 1 ? "101" : "202";
    const track = {
      id: "cached-en",
      language: "English",
      language_code: "en",
      codec: "srt",
      format: "srt",
      renderable: true,
      proxy_url: `/api/library/items/${key}/subtitles/cached-en/file`,
    };
    await route.fulfill({
      json: {
        ok: true,
        channel_id: "ch-1",
        plex_rating_key: key,
        media_type: "movie",
        original_language: "ja",
        household_language: "en",
        preferred_languages: ["en"],
        plex_streams: [track],
        cached_track: track,
        has_preferred: true,
        can_download: false,
      },
    });
  });
  const files: string[] = [];
  await page.route("**/api/library/items/*/subtitles/cached-en/file", async (route) => {
    files.push(new URL(route.request().url()).pathname.split("/")[4]);
    await route.fulfill({ contentType: "text/vtt", body: "WEBVTT\n\n00:00.000 --> 01:00.000\nHello\n" });
  });

  await page.goto("/live?mode=watch&channel=ch-1");
  await expect.poll(() => files, { timeout: 15_000 }).toContain("202");
  expect(files).not.toContain("101");
});
