import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Item 11 Part 8 — Ask the curator from the Watch player (New look).
 * Covers desktop 420 px right panel (keeps playing, dimmed picture, hotkey isolation,
 * playhead context in chat request, new-tab title links, Esc/close), phone bottom
 * sheet (auto-pause/resume, inline confirm before navigating on title links), and
 * graceful unconfigured LLM state.
 */

const FIXTURE_M3U8 = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

function sseBody(
  events: Array<{ event: string; data: Record<string, unknown> }>,
) {
  return (
    events
      .map(
        (entry) =>
          `event: ${entry.event}\ndata: ${JSON.stringify(entry.data)}\n\n`,
      )
      .join("") + "\n"
  );
}

async function stubWatch(
  page: Page,
  {
    llmConfigured = true,
    mediaType = "movie",
  }: { llmConfigured?: boolean; mediaType?: string } = {},
) {
  resetMockCertifications();
  await mockCuratorApis(page);
  const user = {
    id: "u-member",
    display_name: "Sam",
    role: "member",
  };

  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: true,
          plex_enabled: true,
          llm_configured: llmConfigured,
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
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user,
      }),
    }),
  );

  await page.route("**/api/persona", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        curator_name: "Ada",
        tagline: "Warm midnight programmer",
      }),
    }),
  );

  await page.route("**/api/personas", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        default_persona_id: "default",
        personas: [
          {
            id: "default",
            name: "Ada",
            tagline: "Warm midnight programmer",
            is_default: true,
          },
        ],
      }),
    }),
  );

  await page.route("**/api/threads", (route) => {
    if (route.request().method() === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ session_id: "watch-thread-1" }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        { id: "watch-thread-1", title: "Watch chat", persona_id: "default" },
      ]),
    });
  });

  await page.route("**/api/threads/*/messages", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ session_id: "watch-thread-1", messages: [] }),
    }),
  );

  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        streams: [],
        preferred_languages: ["en"],
      }),
    }),
  );

  await page.route("**/api/title/movie/42**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        media_type: "movie",
        tmdb_id: 42,
        rating_key: "rk-42",
        title: "Sample Companion Feature",
        year: 1954,
        runtime_minutes: 98,
        in_library: true,
        genres: ["Mystery"],
        overview: "A quiet companion title for testing navigation.",
      }),
    }),
  );

  const episode = mediaType === "episode";
  await page.route("**/api/library/playback/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (req.method() === "POST" && url.pathname.endsWith("/start")) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "sess-watch-curator",
          stream_url: "/api/library/playback/sess-watch-curator/index.m3u8",
          duration_ms: 5_400_000,
          view_offset_ms: 0,
          title: episode ? "[Episode title]" : "[Movie title]",
          year: episode ? null : 1949,
          show_title: episode ? "[Show title]" : "",
          season: episode ? 2 : null,
          episode: episode ? 5 : null,
          media_type: mediaType,
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: "rk-watch",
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
    if (req.method() === "POST") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "video/mp2t",
      body: Buffer.from([]),
    });
  });
}

/** Instrument the fixture <video> so pause()/play() and currentTime can be observed cleanly. */
async function attachControllableVideo(
  page: Page,
  initialSeconds: number,
  initialPlaying = true,
) {
  // The film has to be open first: opening it pauses and starts the video itself.
  // Until the pre-roll question is answered it is held, and carries no autoplay.
  await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
  await expect(page.getByTestId("library-player-video")).toHaveAttribute("autoplay", /.*/);
  await page.evaluate(
    ({ at, startPlaying }) => {
      const video = document.querySelector("video");
      if (!video) return;
      let isPaused = !startPlaying;
      const state = { pauseCalls: 0, playCalls: 0 };
      (window as unknown as Record<string, unknown>).__watchVideoProbe = state;
      Object.defineProperty(video, "duration", {
        configurable: true,
        get: () => 5400,
      });
      Object.defineProperty(video, "currentTime", {
        configurable: true,
        get: () => at,
        set: () => {},
      });
      Object.defineProperty(video, "paused", {
        configurable: true,
        get: () => isPaused,
      });
      Object.defineProperty(video, "pause", {
        configurable: true,
        value: () => {
          state.pauseCalls += 1;
          isPaused = true;
          video.dispatchEvent(new Event("pause"));
        },
      });
      Object.defineProperty(video, "play", {
        configurable: true,
        value: () => {
          state.playCalls += 1;
          isPaused = false;
          video.dispatchEvent(new Event("playing"));
          return Promise.resolve();
        },
      });
      video.dispatchEvent(new Event("timeupdate"));
      // A playing video reports its time several times a second; do the same, so a
      // player that is still mounting catches the next one.
      const ticking = video as HTMLVideoElement & { __ticker?: number };
      window.clearInterval(ticking.__ticker);
      ticking.__ticker = window.setInterval(() => video.dispatchEvent(new Event("timeupdate")), 250);
      if (startPlaying) {
        video.dispatchEvent(new Event("playing"));
      }
    },
    { at: initialSeconds, startPlaying: initialPlaying },
  );
}

test.describe("Watch — Ask the curator panel", () => {
  test("desktop: 420 px drawer keeps film playing, sends title + playhead context, isolates hotkeys, opens title links in new tab", async ({
    page,
  }) => {
    const capturedBodies: Array<Record<string, unknown>> = [];
    await stubWatch(page);

    await page.route("**/api/chat/stream", async (route) => {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      capturedBodies.push(body);
      const reply =
        "That actor also led [Sample Companion Feature](/title/movie/42) a few years later.";
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream; charset=utf-8",
        body: sseBody([
          { event: "token", data: { content: reply } },
          {
            event: "done",
            data: {
              session_id: "watch-thread-1",
              message: {
                id: "asst-watch-1",
                blocks: [
                  { type: "text", content: reply },
                  { type: "sources", items: [{ title: "Example Film", url: "https://en.wikipedia.org/wiki/Example_Film", license: "CC BY-SA 4.0" }] },
                ],
              },
            },
          },
        ]),
      });
    });

    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto("/watch/rk-watch");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await attachControllableVideo(page, 42 * 60 + 10, true);

    // Trigger from top bar action button.
    await page.getByTestId("pl-ask-curator").click();

    const panel = page.getByTestId("pl-curator-panel");
    await expect(panel).toBeVisible();
    await expect(page.getByTestId("pl-curator-dim")).toBeVisible();

    // 420 px right drawer over the picture.
    const box = await panel.boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.width)).toBe(420);

    // Playback stayed active (never auto-paused on desktop).
    const afterOpen = await page.evaluate(() => {
      const video = document.querySelector("video");
      const probe = (
        window as unknown as Record<string, { pauseCalls: number }>
      ).__watchVideoProbe;
      return { paused: video?.paused, pauseCalls: probe?.pauseCalls ?? 0 };
    });
    expect(afterOpen.paused).toBe(false);
    expect(afterOpen.pauseCalls).toBe(0);

    // Context pill shows title + playhead timestamp.
    await expect(page.getByTestId("pl-curator-context")).toContainText(
      "[Movie title] (1949) · 42:10",
    );

    // Mutual exclusivity: opening Audio & subtitles closes curator panel, and vice versa.
    await page.getByTestId("library-cc").click();
    await expect(page.getByTestId("library-cc-picker")).toBeVisible();
    await expect(panel).toHaveCount(0);
    await page.getByTestId("pl-subs-close").click();
    await page.getByTestId("pl-ask-curator").click();
    await expect(panel).toBeVisible();

    // Typing Watch hotkeys (k, Space, f, j, l) in composer must NOT trigger player shortcuts.
    const input = page.getByTestId("pl-curator-input");
    await input.click();
    await page.keyboard.type("Who is Karl from film loop?");
    await expect(input).toHaveValue("Who is Karl from film loop?");

    const afterTyping = await page.evaluate(() => {
      const video = document.querySelector("video");
      const probe = (
        window as unknown as Record<string, { pauseCalls: number }>
      ).__watchVideoProbe;
      return { paused: video?.paused, pauseCalls: probe?.pauseCalls ?? 0 };
    });
    expect(afterTyping.paused).toBe(false);
    expect(afterTyping.pauseCalls).toBe(0);

    // Submit and confirm playhead + title context is sent to POST /api/chat/stream.
    await page.getByTestId("pl-curator-send").click();
    await expect(page.getByTestId("answer-sources").getByRole("link")).toHaveAttribute("target", "_blank");
    await expect(page.getByTestId("pl-curator-msg-assistant")).toContainText(
      "Sample Companion Feature",
    );

    expect(capturedBodies).toHaveLength(1);
    expect(capturedBodies[0]?.message).toBe("Who is Karl from film loop?");
    expect(capturedBodies[0]?.context).toEqual({
      type: "title",
      id: "rk-watch",
      title: "[Movie title] (1949)",
      position_s: 2530,
    });

    // Title link opens in a new tab on desktop so playback isn't disturbed.
    const titleLink = panel.getByTestId("message-title-link");
    await expect(titleLink).toHaveAttribute("href", "/title/movie/42?rec=chat%3Aasst-watch-1");
    await expect(titleLink).toHaveAttribute("target", "_blank");
    await expect(titleLink).toHaveAttribute("rel", /noopener/);

    // Escape closes the panel and returns cleanly to the film.
    await page.keyboard.press("Escape");
    await expect(panel).toHaveCount(0);
    await expect(page.getByTestId("library-player")).toBeVisible();

    // Re-open and dismiss with the close button.
    await page.getByTestId("pl-ask-curator").click();
    await expect(panel).toBeVisible();
    await page.getByTestId("pl-curator-close").click();
    await expect(panel).toHaveCount(0);
  });

  test("on a phone, a film still starting waits behind the panel and starts when it closes", async ({ page }) => {
    await stubWatch(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.addInitScript(() => {
      const calls: string[] = [];
      (window as unknown as { __calls: string[] }).__calls = calls;
      HTMLMediaElement.prototype.play = function () {
        calls.push("play");
        return Promise.resolve();
      };
    });
    let arrive = () => {};
    const slow = new Promise<void>((resolve) => (arrive = resolve));
    await page.route("**/sess-watch-curator/index.m3u8*", async (route) => {
      await slow;
      await route.fallback();
    });
    const calls = () => page.evaluate(() => (window as unknown as { __calls: string[] }).__calls.length);

    await page.goto("/watch/rk-watch");
    await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
    await page.getByTestId("pl-ask-curator").click();
    await expect(page.getByTestId("pl-curator-panel")).toBeVisible();
    const before = await calls();

    const playlist = page.waitForResponse((response) => response.url().includes("index.m3u8"));
    arrive();
    await playlist;
    await page.waitForTimeout(500);
    expect(await calls(), "the film started behind the panel").toBe(before);

    await page.getByTestId("pl-curator-close").click();
    await expect.poll(calls).toBeGreaterThan(before);
  });

  test("a film held behind the panel starts when the panel no longer covers it", async ({ page }) => {
    await stubWatch(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.route("**/sess-watch-curator/index.m3u8*", () => {});
    await page.goto("/watch/rk-watch");
    const film = page.getByTestId("library-player-video");
    await expect(film).toHaveAttribute("src", /.+/);
    await page.getByTestId("pl-ask-curator").click();
    await expect(page.getByTestId("pl-curator-panel")).toHaveClass(/pl-curator-panel--sheet/);
    await expect(film).not.toHaveAttribute("autoplay", /.*/);

    await page.setViewportSize({ width: 1280, height: 800 });
    await expect(page.getByTestId("pl-curator-panel")).toBeVisible();
    await expect(film).toHaveAttribute("autoplay", /.*/);
  });

  test("on a phone, a pre-roll that arrives behind the panel waits for it to close", async ({ page }) => {
    await stubWatch(page);
    await page.setViewportSize({ width: 390, height: 844 });
    let answer = () => {};
    const slow = new Promise<void>((resolve) => (answer = resolve));
    await page.route("**/api/preroll/next**", async (route) => {
      await slow;
      await route.fulfill({ json: { id: "bumper-1", url: "/api/preroll/bumper-1/file", title: "Bumper" } });
    });
    await page.goto("/watch/rk-watch");
    await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
    await page.getByTestId("pl-ask-curator").click();
    await expect(page.getByTestId("pl-curator-panel")).toBeVisible();
    const answered = page.waitForResponse((response) => response.url().includes("/preroll/next"));
    answer();
    await answered;
    await page.waitForTimeout(300);
    await expect(page.locator("video.preroll-stage-video")).toHaveCount(0);
    await page.getByTestId("pl-curator-close").click();
    await expect(page.locator("video.preroll-stage-video")).toBeVisible();
  });

  test("on a phone, a pre-roll covered by the panel goes on where it was", async ({ page }) => {
    await stubWatch(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.route("**/bumper-b1.mp4", () => {});
    await page.route("**/api/preroll/next**", (route) =>
      route.fulfill({ json: { id: "bumper-1", url: "/bumper-b1.mp4", title: "[Bumper]" } }),
    );
    await page.goto("/watch/rk-watch");
    const bumper = page.locator("video.preroll-stage-video");
    await expect(bumper).toBeVisible();
    await bumper.evaluate((video) => {
      Object.defineProperty(video, "currentTime", { configurable: true, get: () => 4 });
      video.dispatchEvent(new Event("timeupdate"));
    });
    await page.getByTestId("pl-ask-curator").click();
    await expect(page.getByTestId("pl-curator-panel")).toBeVisible();
    await expect(bumper).toHaveCount(0);
    await page.getByTestId("pl-curator-close").click();
    await expect(bumper).toBeVisible();
    expect(
      await bumper.evaluate((video: HTMLVideoElement) => {
        video.dispatchEvent(new Event("loadedmetadata"));
        return video.currentTime;
      }),
    ).toBe(4);
  });

  test("mobile (390×844): renders bottom sheet, pauses playback on open, resumes on close, confirms before leaving on title links", async ({
    page,
  }) => {
    await stubWatch(page);

    await page.route("**/api/chat/stream", async (route) => {
      const reply = "Try [Sample Companion Feature](/title/movie/42) next.";
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream; charset=utf-8",
        body: sseBody([
          { event: "token", data: { content: reply } },
          {
            event: "done",
            data: {
              session_id: "watch-thread-1",
              message: {
                id: "asst-watch-mobile",
                blocks: [{ type: "text", content: reply }],
              },
            },
          },
        ]),
      });
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/watch/rk-watch");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await attachControllableVideo(page, 18 * 60 + 5, true);

    // Open Ask the curator -> bottom sheet + automatic pause.
    await page.getByTestId("pl-ask-curator").click();
    const panel = page.getByTestId("pl-curator-panel");
    await expect(panel).toBeVisible();
    await expect(panel).toHaveClass(/pl-curator-panel--sheet/);

    const box = await panel.boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.width)).toBe(390);
    expect(box!.y).toBeGreaterThan(100);

    const pausedState = await page.evaluate(() => {
      const video = document.querySelector("video");
      const probe = (
        window as unknown as Record<
          string,
          { pauseCalls: number; playCalls: number }
        >
      ).__watchVideoProbe;
      return {
        paused: video?.paused,
        pauseCalls: probe?.pauseCalls ?? 0,
        playCalls: probe?.playCalls ?? 0,
      };
    });
    expect(pausedState.paused).toBe(true);
    expect(pausedState.pauseCalls).toBe(1);

    // Close sheet -> resumes playback automatically since it was playing before opening.
    await page.getByTestId("pl-curator-close").click();
    await expect(panel).toHaveCount(0);
    const resumedState = await page.evaluate(() => {
      const video = document.querySelector("video");
      const probe = (window as unknown as Record<string, { playCalls: number }>)
        .__watchVideoProbe;
      return { paused: video?.paused, playCalls: probe?.playCalls ?? 0 };
    });
    expect(resumedState.paused).toBe(false);
    expect(resumedState.playCalls - pausedState.playCalls).toBe(1);

    // Re-open, ask a question, and tap the title link -> must prompt before navigating away.
    await page.getByTestId("pl-ask-curator").click();
    await expect(panel).toBeVisible();
    await page.getByTestId("pl-curator-input").fill("What else?");
    await page.getByTestId("pl-curator-send").click();
    const titleLink = panel.getByTestId("message-title-link");
    await expect(titleLink).toBeVisible();
    await expect(titleLink).not.toHaveAttribute("target", "_blank");

    await titleLink.click();
    const confirmBar = page.getByTestId("pl-curator-confirm");
    await expect(confirmBar).toBeVisible();
    await expect(confirmBar).toContainText(
      "Leave the film to open Sample Companion Feature?",
    );
    expect(page.url()).toContain("/watch/rk-watch");

    // Cancel keeps us in Watch.
    await page.getByTestId("pl-curator-confirm-cancel").click();
    await expect(confirmBar).toHaveCount(0);
    expect(page.url()).toContain("/watch/rk-watch");

    // Confirming Open navigates to the title page.
    await titleLink.click();
    await expect(confirmBar).toBeVisible();
    await page.getByTestId("pl-curator-confirm-open").click();
    await expect(page).toHaveURL(/\/title\/movie\/42/);
  });

  test("unconfigured LLM shows a calm inline notice without disrupting playback", async ({
    page,
  }) => {
    await stubWatch(page, { llmConfigured: false });
    await page.setViewportSize({ width: 1440, height: 810 });
    await page.goto("/watch/rk-watch");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await attachControllableVideo(page, 600, true);

    await page.getByTestId("pl-ask-curator").click();
    await expect(page.getByTestId("pl-curator-unconfigured")).toBeVisible();
    await expect(page.getByTestId("pl-curator-unconfigured")).toContainText(
      "Curator chat isn’t set up yet",
    );
    await expect(page.getByTestId("pl-curator-input")).toHaveCount(0);

    const paused = await page.evaluate(
      () => document.querySelector("video")?.paused,
    );
    expect(paused).toBe(false);
  });
});
