/**
 * Resume without a question: Play and Resume go on where this member was,
 * "Play from start" starts at the beginning, and only a bare address asks,
 * before anything is opened.
 */
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis } from "./fixtures/api-mocks";

const RESUME = { plex_rating_key: "plex-949", offset_ms: 3_600_000, total_ms: 5_520_000, remaining_ms: 1_920_000, progress_pct: 65 };

async function openWith(page: Page, { place = true } = {}) {
  const starts: any[] = [];
  const prepared: string[] = [];
  await mockCuratorApis(page);
  await page.route("**/api/playback/prepare", async (route) => {
    prepared.push(route.request().postDataJSON().rating_key);
    await route.fulfill({
      json: {
        ok: true,
        resume: place ? { rating_key: "plex-949", offset_ms: 3_600_000, duration_ms: 5_520_000, title: "Heat", media_type: "movie" } : null,
      },
    });
  });
  await page.route("**/api/library/playback/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/start")) {
      const body = route.request().postDataJSON();
      starts.push(body);
      const offset = body.start_over ? 0 : 3_600_000;
      return route.fulfill({
        json: {
          session_id: "s1", stream_url: "/api/library/playback/s1/index.m3u8", duration_ms: 5_520_000,
          view_offset_ms: offset, can_resume: offset > 0, title: "Heat", media_type: "movie", rating_key: "plex-949",
        },
      });
    }
    if (path.endsWith(".m3u8")) {
      return route.fulfill({ contentType: "application/vnd.apple.mpegurl", body: "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nseg0.ts\n#EXT-X-ENDLIST\n" });
    }
    return route.fulfill({ json: { ok: true } });
  });
  await page.route("**/api/title/movie/949**", (route) =>
    route.fulfill({
      json: { media_type: "movie", title: "Heat", year: 1995, tmdb_id: 949, in_library: true, rating_key: "plex-949", plex_machine_id: "m", resume: RESUME },
    }),
  );
  return { starts, prepared };
}

const gate = (page: Page) => page.getByTestId("library-resume-gate");

test.describe("Watch → Resume", () => {
  test("a play from a curator's pick says which pick, and a reload still does", async ({ page }) => {
    const { starts } = await openWith(page);
    await page.goto("/watch/plex-949?resume=1&rec=chat%3Amessage-1");
    await expect.poll(() => starts.length).toBe(1);
    expect(starts[0].rec).toBe("chat:message-1");
    await expect(page).toHaveURL(/\/watch\/plex-949$/);
    await page.reload();
    await expect.poll(() => starts.length).toBe(2);
    expect(starts[1].rec).toBe("chat:message-1");
  });

  test("Resume on the title page plays on, with no question", async ({ page }) => {
    const { starts } = await openWith(page);
    await page.goto("/title/movie/949");
    await expect(page.getByTestId("td-resume-btn")).toContainText("Resume · 32 min left");
    await page.getByTestId("td-resume-btn").click();
    await expect.poll(() => starts.length).toBe(1);
    expect(starts[0].start_over).toBe(false);
    await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
    await expect(gate(page)).toHaveCount(0);
  });

  test("Play from start plays from the beginning once; a reload goes on from there", async ({ page }) => {
    const { starts } = await openWith(page);
    await page.goto("/title/movie/949");
    await page.getByTestId("play-from-start-toggle").click();
    await page.getByTestId("play-from-start").click();
    await expect.poll(() => starts.length).toBe(1);
    expect(starts[0].start_over).toBe(true);
    await expect(gate(page)).toHaveCount(0);
    await expect(page).toHaveURL(/\/watch\/plex-949$/);
    await page.reload();
    await expect.poll(() => starts.length).toBe(2);
    expect(starts[1].start_over).toBe(false);
    await expect(gate(page)).toHaveCount(0);
  });

  test("Start over in the More menu starts at the beginning", async ({ page }) => {
    const { starts } = await openWith(page);
    await page.goto("/watch/plex-949?start_over=1");
    await expect.poll(() => starts.length).toBe(1);
    expect(starts[0].start_over).toBe(true);
    await expect(gate(page)).toHaveCount(0);
  });

  for (const [choice, startOver] of [["Resume", false], ["Start over", true]] as const) {
    test(`a bare address asks before anything opens, then does what you say: ${choice}`, async ({ page }) => {
      const { starts } = await openWith(page);
      await page.goto("/watch/plex-949");
      await expect(gate(page)).toContainText("Heat");
      await expect(gate(page)).toContainText("From 1:00:00");
      expect(starts).toEqual([]);
      await gate(page).getByRole("button", { name: choice }).click();
      await expect.poll(() => starts.length).toBe(1);
      expect(starts[0].start_over).toBe(startOver);
      await expect(gate(page)).toHaveCount(0);
      await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
    });
  }

  test("a bare address with no saved place just plays", async ({ page }) => {
    const { starts } = await openWith(page, { place: false });
    await page.route("**/api/library/playback/start", (route) => {
      starts.push(route.request().postDataJSON());
      return route.fulfill({ json: { session_id: "s1", stream_url: "/api/library/playback/s1/index.m3u8", duration_ms: 5_520_000, view_offset_ms: 0, title: "Heat", media_type: "movie", rating_key: "plex-949" } });
    });
    await page.goto("/watch/plex-949");
    await expect.poll(() => starts.length).toBe(1);
    await expect(gate(page)).toHaveCount(0);
  });

  test("the mini window says Resume and offers the beginning", async ({ page }) => {
    const { starts } = await openWith(page);
    await page.route("**/api/library/feeds/hub**", (route) =>
      route.fulfill({ json: { rails: { continue_watching: { items: [{ id: 1, tmdb_id: 949, media_type: "movie", title: "Heat", in_library: true, rating_key: "plex-949", play_rating_key: "plex-949", view_offset_ms: 3_600_000, duration_ms: 5_520_000 }] } } } }),
    );
    await page.goto("/explore");
    await page.getByTestId("ex-continue-card-resume").locator("a").last().click();
    const drawer = page.getByTestId("title-detail-drawer");
    await expect(drawer.getByTestId("title-detail-play")).toContainText("Resume · 32 min left");
    await drawer.getByTestId("play-from-start-toggle").click();
    await page.getByTestId("play-from-start").click();
    await expect.poll(() => starts.length).toBe(1);
    expect(starts[0].start_over).toBe(true);
    await expect(drawer).toHaveCount(0);
  });

  test("pointing at Play on a card wakes the disk, and pressing it plays on", async ({ page }) => {
    const { starts, prepared } = await openWith(page);
    await page.route("**/api/library/feeds/hub**", (route) =>
      route.fulfill({ json: { rails: { continue_watching: { items: [{ id: 1, tmdb_id: 949, media_type: "movie", title: "Heat", in_library: true, rating_key: "plex-949", play_rating_key: "plex-949", view_offset_ms: 3_600_000, duration_ms: 5_520_000 }] } } } }),
    );
    await page.goto("/explore");
    const play = page.getByTestId("ex-continue-play").first();
    await expect(play).toBeVisible();
    expect(prepared).toEqual([]);
    await play.hover();
    await expect.poll(() => prepared).toEqual(["plex-949"]);
    await play.click();
    await expect.poll(() => starts.length).toBe(1);
    expect(starts[0].start_over).toBe(false);
    await expect(gate(page)).toHaveCount(0);
  });
});
