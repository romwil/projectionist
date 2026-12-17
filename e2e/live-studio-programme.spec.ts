import { test, expect, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/** Live Studio · Programme (design/boards/live-studio/programme.html), mocked app. Placeholder names only. */

const HOUR = 3600_000;

function airing(
  id: string,
  title: string,
  startMs: number,
  extra: Record<string, unknown> = {},
) {
  return {
    id,
    starts_at_ms: startMs,
    ends_at_ms: startMs + HOUR,
    kind: "content",
    rating_key: `rk-${id}`,
    title,
    show_title: null,
    season: null,
    episode: null,
    media_type: "movie",
    content_rating: "PG",
    year: 1950,
    summary: null,
    source_id: "s-list",
    block_id: null,
    pinned: false,
    why: "A rainy-night pick from the list.",
    ...extra,
  };
}

function source(
  id: string,
  kind: string,
  label: string,
  extra: Record<string, unknown> = {},
) {
  return {
    id,
    channel_id: "fn",
    kind,
    ref: `${id}-ref`,
    label,
    weight: 2,
    position: 0,
    rules: {},
    match_count: 40,
    match_minutes: 4000,
    ...extra,
  };
}

function detail() {
  return {
    id: "fn",
    number: 104,
    name: "Example Noir",
    icon_url: "",
    enabled: true,
    youth_safe: false,
    sort_order: 104,
    rules: { order: "shuffle", no_repeat_days: 14 },
    look: {},
    source_count: 2,
    sources_brief: [],
    block_count: 0,
    block_patterns: [],
    programme_until_ms: Date.now() + 14 * 24 * HOUR,
    on_now: null,
    up_next: null,
    tonight: null,
    health: null,
    job: { state: "idle" },
    sources: [
      source("s-list", "list", "Example List", { position: 0 }),
      source("s-show", "show", "Show A", {
        position: 1,
        weight: 1,
        rules: { order: "in_order", season_from: 1, season_to: 3 },
      }),
    ],
    blocks: [],
    specials: [],
  };
}

const NOW = Date.now();
const LOCKED_UNTIL = NOW + 6 * HOUR;

function tomorrowAt(hour: number): number {
  const d = new Date(NOW);
  d.setDate(d.getDate() + 1);
  d.setHours(hour, 0, 0, 0);
  return d.getTime();
}

function dayIndexOf(ms: number): number {
  const a = new Date(NOW);
  a.setHours(0, 0, 0, 0);
  const b = new Date(ms);
  b.setHours(0, 0, 0, 0);
  return Math.round((b.getTime() - a.getTime()) / (24 * HOUR));
}

function programme() {
  return [
    airing("on", "Movie A", NOW - 0.5 * HOUR, {
      why: "Example List, next in order.",
    }),
    airing("soon", "Movie B", NOW + 1 * HOUR, { why: "Not aired in 21 days." }),
    airing("u1", "Movie C", tomorrowAt(20), {
      why: "Shuffle from Example List.",
    }),
    airing("u2", "Pilot", tomorrowAt(21), {
      show_title: "Show A",
      season: 1,
      episode: 1,
      media_type: "episode",
      source_id: "s-show",
      why: "Next episode in order.",
    }),
    airing("u3", "Movie D", tomorrowAt(22), {
      pinned: true,
      why: "Pinned by you.",
    }),
  ];
}

type Calls = {
  actions: { id: string; action: string; body: Record<string, unknown> }[];
  specials: Record<string, unknown>[];
  previews: Record<string, unknown>[];
};

async function mockProgramme(page: Page): Promise<Calls> {
  const data = detail();
  const calls: Calls = { actions: [], specials: [], previews: [] };
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const resp = await route.fetch();
    const body = await resp.json();
    body.features = {
      ...(body.features || {}),
      live_channels_enabled: true,
      live_studio: true,
    };
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
  const json = (route: Route, body: unknown) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  await page.route("**/api/admin/live-studio/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/admin/live-studio", "");
    const method = req.method();
    if (path === "/channels/fn" && method === "GET") return json(route, data);
    if (path === "/channels/fn/programme")
      return json(route, {
        from: NOW,
        to: NOW + 14 * 24 * HOUR,
        airings: programme(),
        locked_until_ms: LOCKED_UNTIL,
      });
    if (path === "/channels/fn/preview") {
      calls.previews.push(req.postDataJSON());
      return json(route, { hours: 168, airings: programme() });
    }
    if (path === "/picker/titles")
      return json(route, {
        titles: [
          {
            rating_key: "m-9",
            title: "Movie Nine",
            year: 1952,
            duration_ms: 110 * 60000,
            content_rating: "PG",
          },
        ],
      });
    if (path === "/channels/fn/specials" && method === "POST") {
      calls.specials.push(req.postDataJSON());
      return json(route, { ok: true });
    }
    const swap = /^\/channels\/fn\/airings\/([^/]+)\/swap-options$/.exec(path);
    if (swap) {
      const start = tomorrowAt(20);
      return json(route, {
        airing_id: swap[1],
        locked: false,
        options: [
          {
            rating_key: "rk-u1",
            title: "Movie C",
            show_title: "",
            season: null,
            episode: null,
            year: 1950,
            media_type: "movie",
            duration_ms: HOUR,
            ends_at_ms: start + HOUR,
            delta_ms: 0,
            source_id: "s-list",
            original: true,
            blocked: "",
          },
          {
            rating_key: "m-2",
            title: "Movie E",
            show_title: "",
            season: null,
            episode: null,
            year: 1947,
            media_type: "movie",
            duration_ms: 101 * 60000,
            ends_at_ms: start + 101 * 60000,
            delta_ms: 41 * 60000,
            source_id: "s-list",
            original: false,
            blocked: "",
          },
          {
            rating_key: "m-3",
            title: "Movie F",
            show_title: "",
            season: null,
            episode: null,
            year: 1953,
            media_type: "movie",
            duration_ms: 47 * 60000,
            ends_at_ms: start + 47 * 60000,
            delta_ms: -13 * 60000,
            source_id: "s-list",
            original: false,
            blocked: "",
          },
          {
            rating_key: "m-4",
            title: "Movie B",
            show_title: "",
            season: null,
            episode: null,
            year: 1949,
            media_type: "movie",
            duration_ms: HOUR,
            ends_at_ms: start + HOUR,
            delta_ms: 0,
            source_id: "s-list",
            original: false,
            blocked: "aired 6 h earlier",
          },
        ],
      });
    }
    const act = /^\/channels\/fn\/airings\/([^/]+)\/([\w-]+)$/.exec(path);
    if (act && method === "POST") {
      calls.actions.push({
        id: act[1],
        action: act[2],
        body: req.postDataJSON() || {},
      });
      return json(route, { ok: true });
    }
    return json(route, {});
  });
  return calls;
}

test.describe("Live Studio · Programme", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("14 days, what's on now, the 6-hour lock and each airing's why", async ({
    page,
  }) => {
    await mockProgramme(page);
    await page.goto("/admin/live-channels/studio/fn/programme");
    await expect(page.getByTestId("lst-programme")).toBeVisible({
      timeout: 15000,
    });
    await expect(page.getByTestId("lst-programme")).toContainText(
      "rebuilt nightly at 4:00",
    );
    await expect(page.getByRole("tab", { selected: true })).toHaveCount(1);
    await expect(page.getByTestId("lsg-day-13")).toBeVisible();
    await expect(page.getByTestId("lsg-onnow-on")).toHaveText("On now");
    await expect(page.getByTestId("lsg-row-on")).toContainText(
      "Example List, next in order.",
    );

    await page.getByTestId(`lsg-day-${dayIndexOf(LOCKED_UNTIL)}`).click();
    await expect(page.getByTestId("lsg-lock-note")).toContainText(
      "Next 6 hours are locked",
    );
    await page.getByTestId(`lsg-day-${dayIndexOf(NOW + HOUR)}`).click();
    await expect(page.getByTestId("lsg-locked-soon")).toBeVisible();
    await expect(page.getByTestId("lsg-swap-soon")).toHaveCount(0);

    await page.getByTestId(`lsg-day-${dayIndexOf(tomorrowAt(20))}`).click();
    const u2 = page.getByTestId("lsg-row-u2");
    await expect(u2).toContainText("Show A");
    await expect(u2).toContainText("S1 E1 · Pilot · 1h");
    await expect(u2).toContainText("Next episode in order.");
    await expect(page.getByTestId("lsg-row-u3")).toContainText("Pinned");
  });

  test("swap and skip stay a preview until Save; Save replays them latest first", async ({
    page,
  }) => {
    const calls = await mockProgramme(page);
    await page.goto("/admin/live-channels/studio/fn/programme");
    await expect(page.getByTestId("lst-programme")).toBeVisible({
      timeout: 15000,
    });
    await page.getByTestId(`lsg-day-${dayIndexOf(tomorrowAt(20))}`).click();

    await page.getByTestId("lsg-swap-u1").click();
    const panel = page.getByTestId("lsg-swap-panel-u1");
    await expect(panel).toContainText("original");
    await expect(page.getByTestId("lsg-opt-m-3")).toContainText("pads 13 min");
    await expect(page.getByTestId("lsg-opt-m-4")).toContainText(
      "aired 6 h earlier",
    );
    await expect(page.getByTestId("lsg-opt-m-4")).toBeDisabled();
    await page.getByTestId("lsg-opt-m-2").click();
    const u1 = page.getByTestId("lsg-row-u1");
    await expect(u1).toContainText("Movie E");
    await expect(u1).toContainText("Was “Movie C”; swapped by you (unsaved).");
    await expect(page.getByTestId("lsg-edited-u1")).toBeVisible();

    await page.getByTestId("lsg-skip-u2").click();
    const bar = page.getByTestId("lsg-savebar");
    await expect(bar).toContainText("2 edits");
    await expect(bar).toContainText(/Swap at 8:00 pm, Skip at 9:00 pm\./);
    await expect(bar).toContainText("Later airings shift by up to 60 min.");
    await expect
      .poll(() => JSON.stringify(calls.previews.at(-1) || {}))
      .toContain(
        '"airing_edits":[{"airing_id":"u2","action":"skip"},{"airing_id":"u1","action":"swap","rating_key":"m-2"}]',
      );
    expect(calls.actions).toEqual([]);

    await page.getByTestId("lsg-save").click();
    await expect
      .poll(() => calls.actions.map((a) => `${a.id}:${a.action}`))
      .toEqual(["u2:skip", "u1:swap"]);
    expect(calls.actions[1].body).toEqual({ rating_key: "m-2" });
    await expect(bar).toHaveCount(0);
  });

  test("Add special: one title tomorrow evening, saved with the bar", async ({
    page,
  }) => {
    const calls = await mockProgramme(page);
    await page.goto("/admin/live-channels/studio/fn/programme");
    await expect(page.getByTestId("lst-programme")).toBeVisible({
      timeout: 15000,
    });
    await page.getByTestId("lsg-add-special").click();
    const dialog = page.getByTestId("lsg-special");
    await expect(dialog).toBeVisible();
    await page.getByTestId("lsg-special-day").selectOption("1");
    await page.getByTestId("lsg-special-time").fill("19:00");
    await page.getByTestId("lsg-special-search").fill("Movie");
    await page.getByTestId("lsg-special-title-m-9").click();
    await page.getByTestId("lsg-special-name").fill("Watch party: Movie Nine");
    await page.getByTestId("lsg-special-why").fill("Watch party night.");
    await page.getByTestId("lsg-special-add").click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByTestId("lsg-list")).toContainText(
      "Watch party: Movie Nine",
    );
    await expect(page.getByTestId("lsg-savebar")).toContainText(
      "Special at 7:00 pm.",
    );
    await page.getByTestId("lsg-save").click();
    await expect.poll(() => calls.specials.length).toBe(1);
    expect(calls.specials[0]).toMatchObject({
      kind: "airing",
      starts_at_ms: tomorrowAt(19),
      rating_key: "m-9",
      title: "Watch party: Movie Nine",
      why: "Watch party night.",
    });
  });

  test.describe("phone", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test("tap an airing for Pin, Swap, Skip and Air next in a sheet", async ({
      page,
    }) => {
      await mockProgramme(page);
      await page.goto("/admin/live-channels/studio/fn/programme");
      await expect(page.getByTestId("lst-programme")).toBeVisible({
        timeout: 15000,
      });
      await page.getByTestId(`lsg-day-${dayIndexOf(tomorrowAt(20))}`).click();
      await expect(page.getByTestId("lsg-swap-u1")).toHaveCount(0);
      await page.getByTestId("lsg-row-u1").click();
      const sheet = page.getByTestId("lsg-sheet");
      await expect(sheet).toBeVisible();
      for (const id of ["pin", "swap", "skip", "air-next"])
        await expect(page.getByTestId(`lsg-sheet-${id}`)).toBeVisible();
      await page.getByTestId("lsg-sheet-air-next").click();
      await expect(sheet).toHaveCount(0);
      await expect(page.getByTestId("lsg-edited-u1")).toBeVisible();
      await expect(page.getByTestId("lsg-savebar")).toContainText(
        "Air next at 8:00 pm.",
      );
    });
  });
});
