import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis } from "./fixtures/api-mocks";

/** Title details open along the bottom of the player, without stopping the film. */

const CAST = [
  ["Samira Cole", "Mara"],
  ["David Park", "Toby"],
  ["Nadia Lin", "Hollis"],
  ["Owen Brooks", "Caleb"],
  ["Priya Nair", "Dr. Rao"],
  ["Liam Mercer", "Kenji"],
  ["Tessa Ward", "June"],
  ["Jon Vale", "The harbor master"],
];

const FILM = {
  media_type: "movie",
  title: "Harbor Watch",
  year: 2022,
  tmdb_id: 90101,
  rating_key: "rk-film",
  in_library: true,
  overview:
    "A coastal hydrographer discovers an unlogged shipping beacon broadcasting outdated tide charts across a fogbound strait, drawing two estranged siblings into a quiet reckoning over what was abandoned on the shoals.",
  genres: ["Mystery", "Drama"],
  runtime_minutes: 128,
  content_rating: "PG-13",
  rating: 8.1,
  release_date: "2022-10-14",
  original_language: "en",
  countries: ["Canada"],
  credits: [
    { name: "Elena Vance", department: "Directing", job: "Director", tmdb_person_id: 501 },
    ...CAST.map(([name, character]) => ({ name, character, department: "Acting" })),
  ],
};

async function open(
  page: Page,
  { episode = false, detailStatus = 200, width = 1366, height = 1024 } = {},
) {
  const stops: string[] = [];
  await mockCuratorApis(page);
  await page.route("**/api/library/items/*/subtitles", (route) =>
    route.fulfill({ json: { ok: true, streams: [], preferred_languages: ["en"] } }),
  );
  await page.route("**/api/title/movie/**", (route) =>
    detailStatus === 200
      ? route.fulfill({ json: FILM })
      : route.fulfill({ status: detailStatus, json: { detail: "Title not available" } }),
  );
  await page.route("**/api/library/tv/episode/**", (route) =>
    route.fulfill({
      json: {
        season_number: 2,
        episode_number: 5,
        episode: {
          rating_key: "rk-film",
          title: "Low Tide",
          summary: "The tower goes quiet.",
          runtime_minutes: 48,
          air_date: "2021-03-05",
        },
        show: { title: "Signal Tower", genres: ["Drama"], tmdb_id: 90201 },
        directors: [{ name: "Ada Reyes" }],
        writers: [{ name: "Tom Hale" }],
        guest_stars: [{ name: "Owen Brooks", character: "Caleb" }],
      },
    }),
  );
  await page.route("**/api/library/playback/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/stop")) stops.push(path);
    if (route.request().method() === "POST" && path.endsWith("/start")) {
      await route.fulfill({
        json: {
          session_id: "sess-watch",
          stream_url: "/api/library/playback/sess-watch/index.m3u8",
          duration_ms: 7_680_000,
          view_offset_ms: 0,
          title: episode ? "Low Tide" : "Harbor Watch",
          show_title: episode ? "Signal Tower" : "",
          season: episode ? 2 : null,
          episode: episode ? 5 : null,
          media_type: episode ? "episode" : "movie",
          can_resume: false,
          next_episode: null,
          poster_url: "",
          rating_key: "rk-film",
        },
      });
      return;
    }
    if (path.endsWith(".m3u8")) {
      await route.fulfill({
        contentType: "application/vnd.apple.mpegurl",
        body: "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:10\n#EXTINF:10.0,\nseg0.ts\n#EXT-X-ENDLIST\n",
      });
      return;
    }
    await route.fulfill({ json: { ok: true } });
  });
  await page.setViewportSize({ width, height });
  await page.goto("/watch/rk-film");
  await expect(page.getByTestId("library-player")).toBeVisible();
  // The test stream never decodes, so say what a playing film would, on every tick.
  await page.evaluate(() => {
    const video = document.querySelector("video")!;
    const own = (name: string, descriptor: PropertyDescriptor) =>
      Object.defineProperty(video, name, { configurable: true, ...descriptor });
    let paused = false;
    own("duration", { get: () => 7680 });
    own("currentTime", { get: () => 2, set: () => {} });
    own("paused", { get: () => paused });
    own("play", { value: () => ((paused = false), Promise.resolve()) });
    own("pause", { value: () => ((paused = true), video.dispatchEvent(new Event("pause"))) });
    window.setInterval(() => {
      if (paused) return;
      video.dispatchEvent(new Event("playing"));
      video.dispatchEvent(new Event("timeupdate"));
    }, 250);
  });
  await expect(page.getByTestId("library-play-toggle")).toHaveAttribute("aria-label", "Pause");
  await expect(page.getByTestId("warmup-screen")).toHaveCount(0);
  await page.getByTestId("library-osd-more").click();
  await page.getByTestId("pl-title-details").click();
  await expect(page.getByTestId("pl-title-info")).toBeVisible();
  return stops;
}

test("a film's story, details and cast open under the controls, and the film goes on", async ({
  page,
}) => {
  const stops = await open(page);
  const panel = page.getByTestId("pl-title-info");
  await expect(page.getByTestId("library-osd-menu")).toHaveCount(0);
  await expect(page.getByTestId("pl-title-story")).toContainText("A coastal hydrographer");
  await expect(page.getByTestId("pl-title-facts")).toContainText("Elena Vance");
  await expect(page.getByTestId("pl-title-facts")).toContainText("PG-13");
  await expect(page.getByTestId("pl-title-people")).toContainText("The harbor master");
  await expect(page).toHaveURL(/\/watch\/rk-film/);
  expect(stops).toEqual([]);

  // Under the controls, inside the screen, with the controls still in reach.
  const box = (await panel.boundingBox())!;
  const controls = (await page.getByTestId("library-osd-transport").boundingBox())!;
  expect(box.y).toBeGreaterThanOrEqual(controls.y + controls.height);
  expect(box.y + box.height).toBeLessThanOrEqual(1024);
  await expect(page.getByTestId("library-skip-forward")).toBeVisible();

  const axe = await new AxeBuilder({ page }).include('[data-testid="pl-title-info"]').analyze();
  expect(axe.violations).toEqual([]);

  await page.getByTestId("pl-title-info-close").click();
  await expect(panel).toHaveCount(0);
  await expect(page.getByTestId("library-player")).toBeVisible();
});

test("the controls stay up while it is open, and Esc closes only the panel", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("pl-title-story")).toBeVisible();
  await page.waitForTimeout(4500);
  await expect(page.getByTestId("library-osd-transport")).toBeVisible();
  await expect(page.getByTestId("library-play-toggle")).toHaveAttribute("aria-label", "Pause");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("pl-title-info")).toHaveCount(0);
  await expect(page).toHaveURL(/\/watch\/rk-film/);
  // The keyboard still works the player afterwards.
  await page.keyboard.press("Space");
  await expect(page.getByTestId("library-play-toggle")).toHaveAttribute("aria-label", "Play");
});

test("its own page is one step away, and opening it stops the film", async ({ page }) => {
  const stops = await open(page);
  await page.getByTestId("pl-title-page").click();
  await expect(page).toHaveURL(/\/title\/movie\/rk-film/);
  await expect.poll(() => stops.length).toBeGreaterThan(0);
});

test("an episode shows its own story and guest stars", async ({ page }) => {
  await open(page, { episode: true });
  await expect(page.getByTestId("pl-title-story")).toHaveText("The tower goes quiet.");
  await expect(page.getByTestId("pl-title-facts")).toContainText("Signal Tower");
  await expect(page.getByTestId("pl-title-people")).toContainText("Owen Brooks");
});

test("details that can't be read say so and the film goes on", async ({ page }) => {
  await open(page, { detailStatus: 404 });
  await expect(page.getByTestId("pl-title-info").getByRole("alert")).toContainText(
    "Title not available",
  );
  await expect(page.getByTestId("library-play-toggle")).toBeVisible();
});

for (const [name, width, height] of [
  ["phone on its side", 844, 390],
  ["phone upright", 390, 844],
  ["tablet upright", 820, 1180],
] as const) {
  test(`fits a ${name}`, async ({ page }) => {
    await open(page, { width, height });
    await expect(page.getByTestId("pl-title-story")).toBeVisible();
    const box = (await page.getByTestId("pl-title-info").boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.y + box.height).toBeLessThanOrEqual(height);
    // The way out is never pushed off the top.
    const top = (await page.locator(".pl-top").boundingBox())!;
    expect(top.y).toBeGreaterThanOrEqual(0);
    const play = (await page.getByTestId("library-play-toggle").boundingBox())!;
    expect(play.y).toBeGreaterThanOrEqual(top.y + 44);
    // Nothing is wider than its column.
    const spill = await page
      .locator(".pl-title-info-body")
      .evaluate((node) => node.scrollWidth - node.clientWidth);
    expect(spill).toBeLessThanOrEqual(0);
  });
}
