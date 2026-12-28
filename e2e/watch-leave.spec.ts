import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * Leaving the player by a real page unload (Back to a full page load, closing the tab):
 * the page is gone before any reply arrives, so the last position and the stop have to
 * go out in one keepalive request. Otherwise the server keeps the stream running.
 */

const PLAYLIST = `#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-PLAYLIST-TYPE:VOD
#EXTINF:10.0,
seg0.ts
#EXT-X-ENDLIST
`;

type Sent = { path: string; body: Record<string, unknown>; keepalive: boolean };
type Kind = "engine" | "library";

const STOP: Record<Kind, string> = {
  engine: "/api/playback/sessions/leave-1/stop",
  library: "/api/library/playback/leave-1/stop",
};

async function openPlayer(page: Page, kind: Kind, session: Record<string, unknown> = {}) {
  resetMockCertifications();
  await mockCuratorApis(page);
  // Playwright does not report a request sent while the page unloads, so record the call itself.
  await page.addInitScript(() => {
    const send = window.fetch;
    window.fetch = (input, init) => {
      const path = String(input);
      if (/playback\/.*\/(stop|progress)$/.test(path)) {
        const sent = JSON.parse(sessionStorage.getItem("test:sent") ?? "[]");
        sent.push({ path, body: JSON.parse(String(init?.body ?? "{}")), keepalive: init?.keepalive === true });
        sessionStorage.setItem("test:sent", JSON.stringify(sent));
      }
      return send(input, init);
    };
  });
  const user = { id: "u-member", display_name: "Sam", role: "member", ui_theme: "lights_down" };
  await page.route("**/api/features", (route) =>
    route.fulfill({
      json: {
        features: { multi_user_enabled: true, plex_enabled: true, llm_configured: true },
        user,
        capabilities: { rooms: false, session_object: false, ...(kind === "engine" ? { native_play: 1 } : {}) },
      },
    }),
  );
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({ json: { authenticated: true, multi_user_enabled: true, user } }),
  );
  const stream = kind === "engine" ? "/api/playback/sessions/leave-1/tok/master.m3u8" : "/api/library/playback/leave-1/index.m3u8";
  const body = {
    session_id: "leave-1",
    rating_key: "rk-leave",
    title: "[Sample Film]",
    media_type: "movie",
    duration_ms: 3_600_000,
    view_offset_ms: 0,
    can_resume: false,
    poster_url: "",
    stream_url: stream,
    ...(kind === "engine"
      ? { native: true, state: "ready", playable: true, plan: "remux", backend: "file", version: 1, master_url: stream, playlist_url: stream }
      : {}),
    ...session,
  };
  await page.route(/\/api\/(library\/playback\/|playback\/sessions)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith(".m3u8")) {
      await route.fulfill({ contentType: "application/vnd.apple.mpegurl", body: PLAYLIST });
    } else if (path.endsWith(".ts")) {
      // Never answered: an empty piece is a broken stream, and the player would start mending it.
      return;
    } else {
      await route.fulfill({ json: /\/(stop|progress|ping)$/.test(path) ? { ok: true } : body });
    }
  });

  // A page left before the session has opened rightly sends no position, so wait for the stream.
  const opened = body.can_resume ? null : page.waitForRequest((request) => request.url().endsWith(".m3u8"));
  await page.setViewportSize({ width: 1440, height: 810 });
  await page.goto("/explore");
  await page.goto("/watch/rk-leave");
  await expect(page.locator("video")).toBeAttached();
  await expect(page.getByTestId("library-player")).toBeVisible();
  await opened;
}

/** The mock never decodes, so give the picture a position. */
async function setPlayhead(page: Page, seconds: number) {
  await page.evaluate((at) => {
    const video = document.querySelector("video");
    if (video) Object.defineProperty(video, "currentTime", { configurable: true, get: () => at, set: () => {} });
  }, seconds);
}

async function sent(page: Page): Promise<Sent[]> {
  return page.evaluate(() => JSON.parse(sessionStorage.getItem("test:sent") ?? "[]"));
}

const stops = async (page: Page) => (await sent(page)).filter((call) => call.path.endsWith("/stop"));

test.describe("Leaving the player by a page unload", () => {
  for (const kind of ["engine", "library"] as const) {
    test(`${kind}: Back to a full page load stops the session once, with the last position`, async ({ page }) => {
      await openPlayer(page, kind);
      await page.waitForTimeout(500);
      await setPlayhead(page, 92);
      await page.getByTestId("library-close").click();
      await expect(page).toHaveURL(/\/explore/);
      expect(await stops(page)).toEqual([
        { path: STOP[kind], body: { time_ms: 92_000, duration_ms: 3_600_000 }, keepalive: true },
      ]);
    });

    test(`${kind}: a page that goes away stops the session once, with the last position`, async ({ page }) => {
      await openPlayer(page, kind);
      await page.waitForTimeout(500);
      await setPlayhead(page, 92);
      await page.goto("/explore");
      expect(await stops(page)).toEqual([
        { path: STOP[kind], body: { time_ms: 92_000, duration_ms: 3_600_000 }, keepalive: true },
      ]);
    });
  }

  test("engine: leaving while Resume is still being asked keeps the saved position", async ({ page }) => {
    await openPlayer(page, "engine", { view_offset_ms: 2_405_000, can_resume: true });
    await expect(page.getByRole("button", { name: /^resume/i }).first()).toBeVisible();
    await page.goto("/explore");
    const calls = await sent(page);
    expect(calls).toEqual([{ path: STOP.engine, body: {}, keepalive: true }]);
  });

  test("engine: a page the browser keeps (iPad lock) keeps its session", async ({ page }) => {
    await openPlayer(page, "engine");
    await page.waitForTimeout(500);
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })));
    expect(await stops(page)).toEqual([]);
  });
});
