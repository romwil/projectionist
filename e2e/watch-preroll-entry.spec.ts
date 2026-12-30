/**
 * Every way of starting a film from 0:00 asks for a pre-roll.
 * Mocked bumper; placeholder titles only.
 */
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis } from "./fixtures/api-mocks";

const BUMPER = { id: "b1", url: "/bumper-b1.mp4", title: "[Bumper]", media_type: "video" };

async function stubMovieStart(page: Page, ratingKey: string) {
  await mockCuratorApis(page);
  await page.route("**/bumper-b1.mp4", () => {});
  await page.route("**/api/preroll/next**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(BUMPER) }),
  );
  await page.route("**/api/playback/prepare", async (route) => {
    await route.fulfill({ json: { ok: true, resume: null } });
  });
  await page.route("**/api/library/playback/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/start")) {
      return route.fulfill({
        json: {
          session_id: "s-preroll",
          stream_url: "/api/library/playback/s-preroll/index.m3u8",
          duration_ms: 5_520_000,
          view_offset_ms: 0,
          can_resume: false,
          title: "[Sample Film]",
          media_type: "movie",
          rating_key: ratingKey,
        },
      });
    }
    if (path.endsWith(".m3u8")) {
      return route.fulfill({
        contentType: "application/vnd.apple.mpegurl",
        body: "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nseg0.ts\n#EXT-X-ENDLIST\n",
      });
    }
    return route.fulfill({ json: { ok: true } });
  });
}

async function expectBumper(page: Page) {
  await expect(page.locator("video.preroll-stage-video")).toHaveCount(1);
}

test.describe("Pre-roll asks from every film start", () => {
  test("title page Play asks", async ({ page }) => {
    await stubMovieStart(page, "rk-90102");
    await page.route("**/api/title/movie/90102**", (route) =>
      route.fulfill({
        json: {
          media_type: "movie",
          title: "[Sample Film]",
          year: 2019,
          tmdb_id: 90102,
          in_library: true,
          rating_key: "rk-90102",
          plex_rating_key: "rk-90102",
          plex_machine_id: "m",
        },
      }),
    );
    await page.goto("/title/movie/90102");
    await page.getByTestId("td-play-btn").click();
    await expectBumper(page);
  });

  test("Tonight's pick Play asks", async ({ page }) => {
    await stubMovieStart(page, "plex-348");
    await page.route("**/api/library/feeds/pick-for-me**", (route) =>
      route.fulfill({
        json: {
          items: [
            {
              title: "[Sample Film]",
              year: 2019,
              media_type: "movie",
              tmdb_id: 348,
              rating_key: "plex-348",
              in_library: true,
            },
          ],
        },
      }),
    );
    await page.goto("/explore");
    await page.getByTestId("ex-hero-play").click();
    await expectBumper(page);
  });

  test("a curator pick asks", async ({ page }) => {
    await stubMovieStart(page, "rk-film");
    await page.goto("/watch/rk-film?resume=1&rec=chat%3Amessage-1");
    await expectBumper(page);
  });

  test("a chat pick asks", async ({ page }) => {
    await stubMovieStart(page, "rk-film");
    await page.goto("/watch/rk-film?resume=1&rec=chat%3Athread-1");
    await expectBumper(page);
  });

  test("a list Play in order asks", async ({ page }) => {
    await stubMovieStart(page, "rk-9101");
    await page.route("**/api/lists/list-mine**", (route) =>
      route.fulfill({
        json: {
          id: "list-mine",
          name: "Weekend list",
          list_kind: "playlist",
          can_edit: true,
          is_owner: true,
          items: [
            {
              id: "i1",
              media_type: "movie",
              title: "[Sample Film]",
              rating_key: "rk-9101",
              in_library: true,
              position: 0,
            },
          ],
        },
      }),
    );
    await page.goto("/lists/list-mine");
    await page.getByTestId("list-play-order").click();
    await expectBumper(page);
  });

  test("Continue watching Play from start asks", async ({ page }) => {
    await stubMovieStart(page, "rk-90102");
    await page.route("**/api/title/movie/90102**", (route) =>
      route.fulfill({
        json: {
          media_type: "movie",
          title: "[Sample Film]",
          year: 2019,
          tmdb_id: 90102,
          in_library: true,
          rating_key: "rk-90102",
          plex_rating_key: "rk-90102",
          plex_machine_id: "m",
          resume: { offset_ms: 3_600_000, duration_ms: 5_520_000, remaining_ms: 1_920_000 },
        },
      }),
    );
    await page.goto("/title/movie/90102");
    await page.getByTestId("play-from-start-toggle").click();
    await page.getByTestId("play-from-start").click();
    await expectBumper(page);
  });

  test("Start over asks", async ({ page }) => {
    await stubMovieStart(page, "rk-film");
    await page.goto("/watch/rk-film?start_over=1");
    await expectBumper(page);
  });

  test("Up next into a film asks", async ({ page }) => {
    await stubMovieStart(page, "rk-next");
    await page.goto("/watch/rk-next?resume=1");
    await expectBumper(page);
  });

  test("a resumed film does not ask", async ({ page }) => {
    await mockCuratorApis(page);
    await page.route("**/api/playback/prepare", async (route) => {
      await route.fulfill({
        json: {
          ok: true,
          resume: { rating_key: "rk-film", offset_ms: 3_600_000, duration_ms: 5_520_000, title: "[Sample Film]", media_type: "movie" },
        },
      });
    });
    await page.route("**/api/library/playback/**", async (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/start")) {
        return route.fulfill({
          json: {
            session_id: "s-resume",
            stream_url: "/api/library/playback/s-resume/index.m3u8",
            duration_ms: 5_520_000,
            view_offset_ms: 3_600_000,
            can_resume: true,
            title: "[Sample Film]",
            media_type: "movie",
            rating_key: "rk-film",
          },
        });
      }
      if (path.endsWith(".m3u8")) {
        return route.fulfill({
          contentType: "application/vnd.apple.mpegurl",
          body: "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:10\n#EXTINF:10,\nseg0.ts\n#EXT-X-ENDLIST\n",
        });
      }
      return route.fulfill({ json: { ok: true } });
    });
    const asked: string[] = [];
    await page.route("**/api/preroll/next**", (route) => {
      asked.push(route.request().url());
      return route.fulfill({ status: 204, body: "" });
    });
    await page.goto("/watch/rk-film?resume=1");
    await expect(page.getByTestId("library-player-video")).toHaveAttribute("src", /.+/);
    expect(asked).toEqual([]);
    await expect(page.locator("video.preroll-stage-video")).toHaveCount(0);
  });
});
