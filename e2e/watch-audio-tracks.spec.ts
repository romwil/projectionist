import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Watch Item 11 Part 5 — Audio track switching:
 *  - Audio track list formatting ("English · 5.1", "Japanese · Stereo", "English · Stereo · Commentary", Default tag)
 *  - Plex audio switch sends current offset, preserves subtitle selection & delay, keeps position within 1 s,
 *    and remembers per member per title across reload
 *  - Engine audio switch shows "Preparing audio…" while on-demand transcode warms up, then switches cleanly
 *  - Failed switch keeps current track active and shows inline error notice inside the panel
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

const ENGINE_MASTER_M3U8 = `#EXTM3U
#EXT-X-VERSION:7
#EXT-X-INDEPENDENT-SEGMENTS
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="English · 5.1",LANGUAGE="eng",DEFAULT=YES,AUTOSELECT=YES,URI="audio/a1/stream.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="English · 7.1",LANGUAGE="eng",DEFAULT=NO,AUTOSELECT=NO,URI="audio/a2/stream.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="Japanese · Stereo",LANGUAGE="jpn",DEFAULT=NO,AUTOSELECT=NO,URI="audio/a3/stream.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=8000000,AUDIO="audio"
av/stream.m3u8
`;

const FIXTURE_VTT = `WEBVTT

00:00:01.000 --> 00:00:05.000
Sample caption line
`;

const PLEX_AUDIO_TRACKS = [
  {
    id: "201",
    language: "English",
    language_code: "eng",
    channels: 6,
    channel_layout: "5.1",
    codec: "eac3",
    title: "English 5.1",
    default: true,
    selected: true,
  },
  {
    id: "202",
    language: "Japanese",
    language_code: "jpn",
    channels: 2,
    channel_layout: "Stereo",
    codec: "aac",
    title: "Japanese",
    default: false,
    selected: false,
  },
  {
    id: "203",
    language: "English",
    language_code: "eng",
    channels: 2,
    channel_layout: "Stereo",
    codec: "ac3",
    title: "Director's Commentary",
    default: false,
    selected: false,
  },
];

type PlexStubOptions = {
  userId?: string;
  displayName?: string;
  theme?: "lights_down" | "lights_up";
  viewOffsetMs?: number;
  failAudioSwitch?: boolean;
};

type PlexAudioCall = {
  sessionId: string;
  audioStreamId: string;
  offsetMs: number;
};

async function stubPlexWatchWithAudio(page: Page, opts: PlexStubOptions = {}) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const userId = opts.userId ?? "u-member";
  const displayName = opts.displayName ?? "Sam";
  const theme = opts.theme ?? "lights_down";
  const viewOffsetMs = opts.viewOffsetMs ?? 0;
  const audioCalls: PlexAudioCall[] = [];
  const user = {
    id: userId,
    display_name: displayName,
    role: "member",
    ui_theme: theme,
  };

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: true,
          plex_enabled: true,
          llm_configured: true,
          play_through_projectionist: false,
        },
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
    const key = match ? match[1] : "rk-audio";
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
            id: "9001",
            label: "English (SRT)",
            language: "English",
            language_code: "eng",
            format: "srt",
            proxy_url: `/api/library/items/${key}/subtitles/9001/file`,
            renderable: true,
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
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(req.postData() || "{}");
      } catch {
        body = {};
      }
      const key = String(body.rating_key || "rk-audio");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: `sess-${key}`,
          stream_url: `/api/library/playback/sess-${key}/index.m3u8`,
          duration_ms: 3_600_000,
          view_offset_ms: viewOffsetMs,
          title: key === "rk-other" ? "[Other movie]" : "[Movie title]",
          year: 1995,
          show_title: "",
          season: null,
          episode: null,
          media_type: "movie",
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: key,
          selected_audio_stream_id: "201",
          audio_tracks: PLEX_AUDIO_TRACKS,
          plex_watch_url: `https://app.plex.tv/desktop/#!/server/mock/details?key=%2Flibrary%2Fmetadata%2F${key}`,
        }),
      });
      return;
    }

    const audioMatch = url.pathname.match(/\/api\/library\/playback\/([^/]+)\/audio$/);
    if (req.method() === "POST" && audioMatch) {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(req.postData() || "{}");
      } catch {
        body = {};
      }
      const sessionId = audioMatch[1];
      const audioStreamId = String(body.audio_stream_id || "");
      const offsetMs = Number(body.offset_ms ?? 0);
      audioCalls.push({ sessionId, audioStreamId, offsetMs });

      if (opts.failAudioSwitch) {
        await route.fulfill({
          status: 502,
          contentType: "application/json",
          body: JSON.stringify({
            detail: "Plex could not switch audio tracks. Continuing with current audio.",
          }),
        });
        return;
      }

      const key = sessionId.replace(/^sess-/, "");
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: sessionId,
          stream_url: `/api/library/playback/${sessionId}/index.m3u8?a=${audioStreamId}&t=${offsetMs}`,
          duration_ms: 3_600_000,
          view_offset_ms: offsetMs,
          title: key === "rk-other" ? "[Other movie]" : "[Movie title]",
          year: 1995,
          show_title: "",
          season: null,
          episode: null,
          media_type: "movie",
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: key,
          selected_audio_stream_id: audioStreamId,
          audio_tracks: PLEX_AUDIO_TRACKS.map((track) => ({
            ...track,
            selected: track.id === audioStreamId,
          })),
        }),
      });
      return;
    }

    if (url.pathname.endsWith(".m3u8")) {
      await route.fulfill({ status: 200, contentType: "application/vnd.apple.mpegurl", body: FIXTURE_M3U8 });
      return;
    }
    if (req.method() === "POST") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "video/mp2t", body: Buffer.from([]) });
  });

  return { audioCalls };
}

async function stubEngineWatchWithAudio(
  page: Page,
  { pollsBeforeReady = 2 }: { pollsBeforeReady?: number } = {},
) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const user = {
    id: "u-member",
    display_name: "Sam",
    role: "member",
    ui_theme: "lights_down",
  };
  let engineCreateCount = 0;
  let audioPostCalls: string[] = [];
  let pollCount = 0;
  let activeTrackId = "a1";
  let preparingTrackId = "";

  function engineTracks() {
    return [
      {
        id: "a1",
        index: 1,
        language: "English",
        language_code: "eng",
        channels: 6,
        channel_layout: "5.1",
        codec: "eac3",
        title: "English 5.1",
        default: true,
        selected: activeTrackId === "a1",
        needs_transcode: false,
        status: "ready",
        ready: true,
      },
      {
        id: "a2",
        index: 2,
        language: "English",
        language_code: "eng",
        channels: 8,
        channel_layout: "7.1",
        codec: "truehd",
        title: "TrueHD 7.1",
        default: false,
        selected: activeTrackId === "a2",
        needs_transcode: true,
        status: preparingTrackId === "a2" && pollCount < pollsBeforeReady ? "preparing" : "ready",
        ready: !(preparingTrackId === "a2" && pollCount < pollsBeforeReady),
      },
      {
        id: "a3",
        index: 3,
        language: "Japanese",
        language_code: "jpn",
        channels: 2,
        channel_layout: "Stereo",
        codec: "aac",
        title: "Japanese",
        default: false,
        selected: activeTrackId === "a3",
        needs_transcode: false,
        status: "ready",
        ready: true,
      },
    ];
  }

  function engineSessionPayload() {
    return {
      session_id: "eng-sess-1",
      rating_key: "rk-engine",
      title: "[Movie title]",
      year: 1998,
      media_type: "movie",
      duration_ms: 3_600_000,
      view_offset_ms: 0,
      can_resume: false,
      playable: true,
      plan: "remux",
      state: "ready",
      master_url: "/api/playback/sessions/eng-sess-1/master.m3u8",
      selected_audio_stream_id: activeTrackId,
      audio_tracks: engineTracks(),
      captions: [],
    };
  }

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: true,
          plex_enabled: true,
          llm_configured: true,
          play_through_projectionist: true,
        },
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
      body: JSON.stringify({ ok: true, streams: [] }),
    }),
  );
  await page.route("**/api/playback/sessions**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname === "/api/playback/sessions") {
      engineCreateCount += 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(engineSessionPayload()),
      });
      return;
    }
    if (req.method() === "POST" && url.pathname.endsWith("/audio")) {
      let body: Record<string, unknown> = {};
      try {
        body = JSON.parse(req.postData() || "{}");
      } catch {
        body = {};
      }
      const nextId = String(body.audio_stream_id || "");
      audioPostCalls.push(nextId);
      if (nextId === "a2") {
        preparingTrackId = "a2";
        pollCount = 0;
        activeTrackId = "a2";
      } else {
        activeTrackId = nextId || activeTrackId;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(engineSessionPayload()),
      });
      return;
    }
    if (req.method() === "GET" && url.pathname === "/api/playback/sessions/eng-sess-1") {
      if (preparingTrackId === "a2") {
        pollCount += 1;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(engineSessionPayload()),
      });
      return;
    }
    if (url.pathname.endsWith("master.m3u8")) {
      await route.fulfill({
        status: 200,
        contentType: "application/vnd.apple.mpegurl",
        body: ENGINE_MASTER_M3U8,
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
    if (req.method() === "DELETE") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
      return;
    }
    await route.fulfill({ status: 200, contentType: "video/mp2t", body: Buffer.from([]) });
  });

  return {
    getCreateCount: () => engineCreateCount,
    getAudioPostCalls: () => audioPostCalls,
    getPollCount: () => pollCount,
  };
}

test.describe("Watch audio track switching", () => {
  test("formats audio track labels with channels, Commentary, and Default badge", async ({ page }) => {
    await stubPlexWatchWithAudio(page);
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto("/watch/rk-audio");
    await expect(page.getByTestId("library-player")).toBeVisible();

    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-cc-picker")).toBeVisible();
    await expect(page.getByTestId("library-audio-picker")).toBeVisible();

    const rows = page.getByTestId("library-audio-track");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText("English · 5.1");
    await expect(rows.nth(0)).toContainText("Default");
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");

    await expect(rows.nth(1)).toContainText("Japanese · Stereo");
    await expect(rows.nth(1)).not.toContainText("Default");
    await expect(rows.nth(1)).toHaveAttribute("aria-checked", "false");

    await expect(rows.nth(2)).toContainText("English · Stereo · Commentary");
    await expect(rows.nth(2)).toHaveAttribute("aria-checked", "false");
  });

  test("Plex audio switch sends current offset, preserves subtitle & timing, stays within 1 s, and remembers per member per title", async ({
    page,
  }) => {
    const tracker = await stubPlexWatchWithAudio(page);
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto("/watch/rk-audio");
    await expect(page.getByTestId("library-player")).toBeVisible();

    // Advance the video playhead to 2:00 (120 s) to verify audio switch preserves position within 1 s.
    // The player sets its clock when the session opens, so move the playhead only after that:
    // the video gets its source from the session.
    await page.waitForFunction(() => Boolean(document.querySelector("video")?.currentSrc));
    await page.evaluate(() => {
      const video = document.querySelector("video");
      if (!video) return;
      Object.defineProperty(video, "currentTime", { value: 120, configurable: true, writable: true });
      video.dispatchEvent(new Event("timeupdate"));
    });
    await expect(page.getByTestId("library-osd-inner")).toContainText("2:00");

    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-cc-picker")).toBeVisible();

    // Select a subtitle track and adjust subtitle timing to +0.2 s.
    await page.getByTestId("library-cc-picker-track").first().click();
    await expect(page.getByTestId("library-cc-picker-sync")).toBeVisible();
    await page.getByTestId("library-cc-picker-sync-later").click();
    await page.getByTestId("library-cc-picker-sync-later").click();
    await expect(page.getByTestId("pl-sync-value")).toHaveText("+0.2 s");

    // Switch audio track to Japanese · Stereo (id 202).
    const audioRows = page.getByTestId("library-audio-track");
    await audioRows.nth(1).click();

    await expect.poll(() => tracker.audioCalls.length).toBe(1);
    expect(tracker.audioCalls[0]).toMatchObject({
      sessionId: "sess-rk-audio",
      audioStreamId: "202",
    });
    // Playhead offset sent is within 1 s of the 120 s position, and UI stays at 2:00.
    expect(Math.abs(tracker.audioCalls[0].offsetMs - 120_000)).toBeLessThanOrEqual(1000);
    await expect(page.getByTestId("library-osd-inner")).toContainText("2:00");

    // Active audio track updated; subtitle track + +0.2 s delay preserved!
    await expect(audioRows.nth(1)).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("library-cc-picker-track").first()).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("pl-sync-value")).toHaveText("+0.2 s");

    // Verify per-member per-title storage key.
    const stored = await page.evaluate(() =>
      window.localStorage.getItem("projectionist.audio_track.u-member:rk-audio"),
    );
    expect(stored).toBe("202");

    // Reload same title as same member -> automatically restores track 202.
    await page.reload();
    await expect(page.getByTestId("library-player")).toBeVisible();
    await expect.poll(() => tracker.audioCalls.length).toBeGreaterThanOrEqual(2);
    expect(tracker.audioCalls[tracker.audioCalls.length - 1].audioStreamId).toBe("202");

    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-audio-track").nth(1)).toHaveAttribute("aria-checked", "true");

    // Switch member -> original default track 201 stays selected (no leak from u-member).
    await page.unrouteAll({ behavior: "ignoreErrors" });
    const otherTracker = await stubPlexWatchWithAudio(page, {
      userId: "u-other",
      displayName: "Alex",
    });
    await page.goto("/watch/rk-audio");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-audio-track").nth(0)).toHaveAttribute("aria-checked", "true");
    expect(otherTracker.audioCalls).toHaveLength(0);
  });

  test("Engine audio switch shows Preparing audio… while on-demand transcode warms up, then switches without restarting session", async ({
    page,
  }) => {
    const engine = await stubEngineWatchWithAudio(page, { pollsBeforeReady: 2 });
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto("/watch/rk-engine");
    await expect(page.getByTestId("library-player")).toBeVisible();

    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-audio-picker")).toBeVisible();

    const rows = page.getByTestId("library-audio-track");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText("English · 5.1");
    await expect(rows.nth(1)).toContainText("English · 7.1");
    await expect(rows.nth(2)).toContainText("Japanese · Stereo");

    // Switch to TrueHD 7.1 track (needs on-demand transcode).
    await rows.nth(1).click();

    // Panel shows "Preparing audio…" while polling until rendition becomes ready.
    await expect(page.getByTestId("library-audio-status")).toContainText("Preparing audio…");

    // After polling completes, Preparing note disappears and track 2 is active.
    await expect(page.getByTestId("library-audio-status")).toHaveCount(0);
    await expect(rows.nth(1)).toHaveAttribute("aria-checked", "true");
    expect(engine.getAudioPostCalls()).toEqual(["a2"]);
    expect(engine.getPollCount()).toBeGreaterThanOrEqual(2);
    // Engine session was NOT recreated (no video restart).
    expect(engine.getCreateCount()).toBe(1);
  });

  test("failed audio switch keeps current track playing and displays inline error in panel", async ({
    page,
  }) => {
    await stubPlexWatchWithAudio(page, { failAudioSwitch: true });
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto("/watch/rk-audio");
    await expect(page.getByTestId("library-player")).toBeVisible();

    await page.getByTestId("library-cc").click();
    const rows = page.getByTestId("library-audio-track");
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");

    // Attempt switch -> mocked 502 error.
    await rows.nth(1).click();

    // Inline error appears inside panel; original track stays selected; player stays live.
    await expect(page.getByTestId("library-audio-error")).toBeVisible();
    await expect(page.getByTestId("library-audio-error")).toContainText("Continuing with current audio");
    await expect(rows.nth(0)).toHaveAttribute("aria-checked", "true");
    await expect(rows.nth(1)).toHaveAttribute("aria-checked", "false");
    await expect(page.getByTestId("library-player")).toBeVisible();
  });

  for (const theme of [
    { pref: "lights_down" as const, attr: "lights-down" },
    { pref: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`passes axe-core WCAG 2 A/AA audit on Audio & subtitles panel in ${theme.pref}`, async ({
      page,
    }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
      await stubPlexWatchWithAudio(page, { theme: theme.pref });
      await page.setViewportSize({ width: 1440, height: 810 });
      await page.goto("/watch/rk-audio");
      await expect(page.getByTestId("library-player")).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);

      await page.getByTestId("library-cc").click();
      await expect(page.getByTestId("library-audio-picker")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include('[data-testid="library-cc-picker"]')
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
    });
  }
});
