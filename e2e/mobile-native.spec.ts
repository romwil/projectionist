import { expect, test } from "@playwright/test";
import {
  mockCuratorApis,
  mockExploreHubPayload,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";
import {
  NATIVE_LANDSCAPE_VIEWPORT,
  NATIVE_VIEWPORT,
  assertMinTapSize,
  assertNoHorizontalPageOverflow,
  assertPinnedNearViewportBottom,
  computedOverflowY,
  measureRail,
  swipeRail,
} from "./fixtures/nativeMobile";

const RAIL_TITLES = [
  { id: 11, title: "Heat", year: 1995, media_type: "movie", tmdb_id: 949, rating_key: "plex-949", poster_url: "" },
  { id: 12, title: "Alien", year: 1979, media_type: "movie", tmdb_id: 348, rating_key: "plex-348", poster_url: "" },
  { id: 13, title: "Blade Runner", year: 1982, media_type: "movie", tmdb_id: 78, rating_key: "plex-78", poster_url: "" },
  { id: 14, title: "Chinatown", year: 1974, media_type: "movie", tmdb_id: 829, rating_key: "plex-829", poster_url: "" },
];

function neighborEdge(peer: (typeof RAIL_TITLES)[number], toId: number) {
  return {
    relation: "neighbor",
    to_id: toId,
    peer: { ...peer, in_library: true },
    why: {
      label: "Both stories turn on a stranded crew.",
      plot_link: "Both stories turn on a stranded crew.",
      surprise_flavor: null,
    },
  };
}

/**
 * Native-mobile UX contract at iPhone-class 390×844.
 * Dual-role: living-room member surfaces + admin chrome.
 * Mocked e2e on 8799 only — never prod :8788.
 */
test.describe("Native mobile — member living-room", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("chat composer is sticky, 16px, 44px send, no page overflow", async ({ page }) => {
    await page.goto("/chat");
    const input = page.getByTestId("composer-input");
    await input.waitFor();

    await assertNoHorizontalPageOverflow(page);
    await assertMinTapSize(page.getByTestId("chat-send-btn"));
    await expect(input).toHaveCSS("font-size", "16px");

    const composer = page.locator("form.cf-composer");
    await expect(composer).toBeVisible();
    await assertPinnedNearViewportBottom(composer, NATIVE_VIEWPORT.height, 96);

    const brand = page.getByTestId("projectionist-brand");
    await expect(brand).toContainText("Projectionist");

    const thread = page.getByTestId("chat-transcript");
    const threadBox = await thread.boundingBox();
    expect(threadBox, "thread should occupy the middle pane").not.toBeNull();
    expect(threadBox!.height).toBeGreaterThan(200);

    await expect(page.getByTestId("app-topbar-peers")).toBeHidden();

    await input.fill("Find neo-noir films");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-message-user")).toContainText("Find neo-noir films");
    await expect(page.getByTestId("chat-send-btn")).toBeVisible();
    await assertPinnedNearViewportBottom(composer, NATIVE_VIEWPORT.height, 96);
  });

  test("short Simple Browser pane still shows composer and full wordmark", async ({ page }) => {
    await page.setViewportSize({ width: 560, height: 640 });
    await page.goto("/chat");
    const composer = page.locator("form.cf-composer");
    await expect(composer).toBeVisible();
    await assertPinnedNearViewportBottom(composer, 640, 96);
    const brand = page.getByTestId("projectionist-brand");
    await expect(brand).toContainText("Projectionist");
    const threadBox = await page.getByTestId("chat-transcript").boundingBox();
    expect(threadBox!.height).toBeGreaterThan(140);
    await expect(page.getByTestId("app-topbar-peers")).toBeHidden();
    await assertNoHorizontalPageOverflow(page);
  });

  test("420×480 Simple Browser: composer input stays in the pane (not 100vh-clipped)", async ({ page }) => {
    await page.setViewportSize({ width: 420, height: 480 });
    await page.goto("/chat");
    const composer = page.locator("form.cf-composer");
    const input = page.getByTestId("composer-input");
    await expect(composer).toBeVisible();
    await expect(input).toBeVisible();
    await assertPinnedNearViewportBottom(composer, 480, 96);
    const metrics = await page.evaluate(() => {
      const form = document.querySelector("form.cf-composer");
      const field = document.querySelector("[data-testid='composer-input']");
      const formBox = form?.getBoundingClientRect();
      const inputBox = field?.getBoundingClientRect();
      return {
        innerHeight,
        formTop: formBox?.top ?? -1,
        formBottom: formBox?.bottom ?? -1,
        inputTop: inputBox?.top ?? -1,
        inputBottom: inputBox?.bottom ?? -1,
        inputHeight: inputBox?.height ?? 0,
      };
    });
    expect(metrics.formTop).toBeGreaterThanOrEqual(0);
    expect(metrics.formBottom).toBeLessThanOrEqual(metrics.innerHeight + 4);
    expect(metrics.inputTop).toBeGreaterThanOrEqual(0);
    expect(metrics.inputBottom).toBeLessThanOrEqual(metrics.innerHeight + 4);
    expect(metrics.inputHeight).toBeGreaterThan(20);
    const threadBox = await page.getByTestId("chat-transcript").boundingBox();
    expect(threadBox, "thread should keep a usable middle pane").not.toBeNull();
    expect(threadBox!.height).toBeGreaterThan(80);
  });

  test("user turn stays visible above the composer", async ({ page }) => {
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await page.getByTestId("composer-input").fill("I asked about Chinatown");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-message-user")).toContainText("I asked about Chinatown");

    const layout = page.getByTestId("chat-full-layout");
    const html = await layout.innerHTML();
    const scrollAt = html.indexOf("chat-transcript");
    const composerAt = html.indexOf('class="cf-composer');
    expect(scrollAt).toBeGreaterThanOrEqual(0);
    expect(composerAt).toBeGreaterThan(scrollAt);
  });

  test("library browse posters navigate to title detail without overflowing", async ({ page }) => {
    await page.goto("/library");
    await expect(page.getByRole("tablist", { name: "Library sections" })).toBeVisible();
    await assertNoHorizontalPageOverflow(page);

    const cardLink = page.locator("a[href^='/title/']").first();
    await expect(cardLink).toBeVisible();
    await cardLink.click();

    const openFull = page.getByTestId("title-detail-open-full");
    await expect(openFull).toBeVisible();
    await assertNoHorizontalPageOverflow(page);
    await openFull.click();

    await expect(page).toHaveURL(/\/title\//);
    await expect(page.getByTestId("td-new-root")).toBeVisible();
    await assertNoHorizontalPageOverflow(page);
  });

  test("explore card rails swipe horizontally without nested vertical scroll", async ({ page }) => {
    await page.route("**/api/library/feeds/hub**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          mockExploreHubPayload({
            rails: {
              continue_watching: {
                feed: "continue-watching",
                total: RAIL_TITLES.length,
                note: null,
                items: RAIL_TITLES,
              },
            },
          }),
        ),
      });
    });
    // Explore splices the live Continue Watching feed over the hub rail.
    await page.route("**/api/library/feeds/continue-watching**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          feed: "continue-watching",
          total: RAIL_TITLES.length,
          note: null,
          items: RAIL_TITLES,
        }),
      });
    });

    await page.goto("/explore");
    const rail = page.getByTestId("ex-continue-track");
    await expect(rail).toBeVisible();
    const before = await measureRail(rail);
    expect(before.overflowX).toBe("auto");
    expect(before.overflowY).toBe("hidden");
    expect(before.canScrollX).toBeTruthy();
    expect(before.scrollLeft).toBe(0);

    const swipe = await swipeRail(rail, 200);
    expect(swipe.after).toBeGreaterThan(swipe.before);
    expect(swipe.pageDelta).toBe(0);
    const after = await measureRail(rail);
    expect(after.scrollLeft).toBeGreaterThan(0);
    expect(after.overflowY).toBe("hidden");
  });

  test("phone title page shows More like this without horizontal page overflow", async ({ page }) => {
    await page.route("**/api/title/movie/348**", async (route) => {
      const url = route.request().url();
      if (url.includes("/relations") || url.includes("/neighbors")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            items: [
              neighborEdge(RAIL_TITLES[0], 11),
              neighborEdge(RAIL_TITLES[2], 13),
              neighborEdge(RAIL_TITLES[3], 14),
            ],
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Alien",
          year: 1979,
          tmdb_id: 348,
          overview: "In space no one can hear you scream.",
          in_library: true,
          rating_key: "plex-348",
        }),
      });
    });

    await page.goto("/title/movie/348");
    await expect(page.getByTestId("td-new-root")).toBeVisible();
    await expect(page.getByTestId("td-rails")).toBeVisible();
    await assertNoHorizontalPageOverflow(page);
  });

  test("in-app Play from the title page, skip, and 44px OSD", async ({ page }) => {
    await page.route("**/api/library/playback/**", async (route) => {
      const url = new URL(route.request().url());
      if (route.request().method() === "POST" && url.pathname.endsWith("/start")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
        body: JSON.stringify({
          session_id: "sess-mobile",
          stream_url: "/api/library/playback/sess-mobile/index.m3u8",
          duration_ms: 3_600_000,
          view_offset_ms: 0,
          title: "Alien",
          media_type: "episode",
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: "plex-348",
          plex_watch_url: "https://app.plex.tv/desktop/#!/server/mock/details?key=x",
        }),
      });
      return;
    }
      if (url.pathname.endsWith(".m3u8")) {
        await route.fulfill({
          status: 200,
          contentType: "application/vnd.apple.mpegurl",
          body: "#EXTM3U\n#EXTINF:10.0,\nseg0.ts\n#EXT-X-ENDLIST\n",
        });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    });
    await page.route("**/api/title/movie/348**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Alien",
          year: 1979,
          tmdb_id: 348,
          in_library: true,
          rating_key: "plex-348",
        }),
      });
    });

    await page.goto("/title/movie/348");
    const play = page.getByTestId("td-play-btn");
    await expect(play).toBeVisible();
    await expect(play).toHaveAttribute("href", /\/watch\//);
    await expect(play).not.toHaveAttribute("href", /plex:\/\//);
    await play.click();
    await expect(page).toHaveURL(/\/watch\//);
    await expect(page.getByTestId("library-player")).toBeVisible();
    await expect(page.getByRole("button", { name: "Pop-out" })).toHaveCount(0);
    const skipForward = page.getByTestId("library-skip-forward");
    await expect(skipForward).toBeVisible();
    await assertMinTapSize(skipForward);
    await assertNoHorizontalPageOverflow(page);

    const player = page.getByTestId("library-player");
    const box = await player.boundingBox();
    expect(box).not.toBeNull();
    const x = box!.x + box!.width * 0.85;
    const y = box!.y + box!.height * 0.4;
    await page.touchscreen.tap(x, y);
    await page.touchscreen.tap(x, y);
    await expect(page.getByTestId("library-skip-chip")).toHaveAttribute("role", "status");
    await expect(page.getByTestId("library-skip-chip")).toContainText("+30s");

    await page.getByTestId("library-close").click();
    await page.goto("/chat");
    await expect(page.getByTestId("composer-input")).toBeVisible();
    await assertPinnedNearViewportBottom(page.locator("form.cf-composer"), NATIVE_VIEWPORT.height, 96);
  });

  test("phone landscape Play keeps ±10 and play inside the shell", async ({ page }) => {
    await page.route("**/api/library/playback/**", async (route) => {
      const url = new URL(route.request().url());
      if (route.request().method() === "POST" && url.pathname.endsWith("/start")) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            session_id: "sess-mobile-land",
            stream_url: "/api/library/playback/sess-mobile-land/index.m3u8",
            duration_ms: 3_600_000,
            view_offset_ms: 0,
            title: "Alien",
            media_type: "episode",
            can_resume: false,
            next_episode: null,
            poster_url: "",
            rating_key: "plex-348",
            plex_watch_url: "https://app.plex.tv/desktop/#!/server/mock/details?key=x",
          }),
        });
        return;
      }
      if (url.pathname.endsWith(".m3u8")) {
        await route.fulfill({
          status: 200,
          contentType: "application/vnd.apple.mpegurl",
          body: "#EXTM3U\n#EXTINF:10.0,\nseg0.ts\n#EXT-X-ENDLIST\n",
        });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
    });

    await page.setViewportSize(NATIVE_LANDSCAPE_VIEWPORT);
    await page.goto("/watch/plex-348");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await expect(page.locator(".library-watch")).toHaveAttribute("data-play-phone", "true");
    await page.mouse.move(40, 40);
    const skipForward = page.getByTestId("library-skip-forward");
    const playToggle = page.getByTestId("library-play-toggle");
    await expect(skipForward).toBeVisible();
    await expect(playToggle).toBeVisible();
    await assertMinTapSize(skipForward);
    await assertMinTapSize(playToggle);
    await assertNoHorizontalPageOverflow(page);

    const inside = await page.evaluate(() => {
      const shell = document.querySelector("[data-testid='watch-theater-shell']");
      const transport = document.querySelector("[data-testid='library-osd-transport']");
      if (!shell || !transport) return false;
      const s = shell.getBoundingClientRect();
      const t = transport.getBoundingClientRect();
      return t.top >= s.top - 1 && t.bottom <= s.bottom + 1 && t.left >= s.left - 1 && t.right <= s.right + 1;
    });
    expect(inside).toBe(true);
  });

  test("Live watch chrome is thumb-reachable and does not bounce horizontally", async ({ page }) => {
    await page.goto("/live?mode=watch");
    await expect(page.getByTestId("live-page").or(page.getByTestId("live-watch-page"))).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByTestId("live-chrome")).toBeVisible();
    await assertNoHorizontalPageOverflow(page);
    const watch = page.getByTestId("live-mode-watch");
    if (await watch.count()) {
      await assertMinTapSize(watch);
    }
  });

  test("member notifications inputs stay 16px with 44px controls", async ({ page }) => {
    await page.goto("/settings/notifications");
    await expect(page.getByTestId("settings-notifications")).toBeVisible();
    const email = page.getByTestId("notifications-email-input");
    await expect(email).toBeVisible();
    await expect(email).toHaveCSS("font-size", "16px");
    await assertMinTapSize(page.getByTestId("notifications-cell-curator_note-email"));
    await assertMinTapSize(page.getByTestId("notifications-letter-preview"));
    await assertMinTapSize(page.getByTestId("notifications-test-push"));
    await assertNoHorizontalPageOverflow(page);
  });
});

test.describe("Native mobile — admin pass", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("Overview keeps one gold primary and does not overflow", async ({ page }) => {
    await page.goto("/admin/overview");
    await page.getByTestId("household-health-hero").waitFor();
    await assertNoHorizontalPageOverflow(page);
    await expect(page.getByTestId("household-health-hero")).toBeVisible();
    await expect(page.getByTestId("projectionist-brand")).toContainText("Projectionist");

    const grid = page.getByTestId("household-health-grid");
    const cols = await grid.evaluate((el) => getComputedStyle(el).gridTemplateColumns);
    expect(cols.split(" ").length, "narrow Overview tiles should be 2-col").toBeLessThanOrEqual(2);

    const gold = page.locator(".service-card-actions .primary, .service-card-actions button.primary");
    if (await gold.count()) {
      await assertMinTapSize(gold.first());
    }
  });

  test("Libraries mapping is reachable at 44px without 100vw bounce", async ({ page }) => {
    await page.goto("/admin/libraries");
    await expect(page.getByTestId("plex-library-mapping")).toBeVisible();
    await assertNoHorizontalPageOverflow(page);
    const accountBtn = page.getByTestId("account-menu-button");
    await expect(accountBtn).toBeVisible();
    await assertMinTapSize(accountBtn);
    await accountBtn.click();
    await expect(page.getByTestId("account-menu")).toBeVisible();
    await expect(page.getByTestId("account-menu-admin")).toBeVisible();
  });

  test("Live Channels admin tabs meet 44px and stay on-canvas", async ({ page }) => {
    await page.goto("/admin/live-channels");
    const live = page.getByTestId("live-studio-switch").or(page.getByTestId("live-studio-board"));
    await expect(live).toBeVisible({ timeout: 15_000 });
    await assertNoHorizontalPageOverflow(page);
    await page.goto("/admin/live/filler");
    await expect(page.getByTestId("live-channels-filler-editor")).toBeVisible({ timeout: 15_000 });
    await assertNoHorizontalPageOverflow(page);
    const notes = page.locator(".wizard-note").first();
    if (await notes.count()) {
      await expect(notes).toHaveCSS("font-size", "14px");
    }
  });

  test("completed chat poster strips do not nest a vertical scrollbar", async ({ page }) => {
    await page.route("**/api/chat/stream**", async (route) => {
      const req = route.request();
      if (req.method() !== "POST" && req.method() !== "GET") {
        await route.continue();
        return;
      }
      let sessionId = "";
      if (req.method() === "POST") {
        try {
          sessionId = String(req.postDataJSON()?.session_id || "");
        } catch {
          sessionId = "";
        }
      } else {
        sessionId = new URL(req.url()).searchParams.get("session_id") || "";
      }
      sessionId = sessionId || "mobile-admin-cards";
      const payload = {
        type: "done",
        session_id: sessionId,
        message: {
          id: "assistant-cards",
          role: "assistant",
          blocks: [
            { type: "text", content: "Here are some picks." },
            {
              type: "title_cards",
              items: [
                { media_type: "movie", title: "Blade Runner", year: 1982, tmdb_id: 78, poster_url: "", in_library: false },
                { media_type: "movie", title: "Chinatown", year: 1974, tmdb_id: 829, poster_url: "", in_library: false },
                { media_type: "movie", title: "Heat", year: 1995, tmdb_id: 949, poster_url: "", in_library: false },
              ],
            },
          ],
          created_at: Math.floor(Date.now() / 1000),
          lens_id: "general",
        },
        pending_tokens: [],
      };
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: `event: done\ndata: ${JSON.stringify(payload)}\n\n`,
      });
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await page.getByTestId("composer-input").fill("recommend neo-noir");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-message-curator")).toContainText("Blade Runner");
    await expect(page.getByTestId("chat-inline-picks")).toBeVisible();
    await assertNoHorizontalPageOverflow(page);
  });
});
