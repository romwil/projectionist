import { test, expect, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/** Live Studio · Studio shell + Pool (design/boards/live-studio/pool.html), mocked app. Placeholder names only. */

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

type Calls = {
  patches: { id: string; body: Record<string, unknown> }[];
  channelPatches: Record<string, unknown>[];
  added: Record<string, unknown>[];
  removed: string[];
  previews: Record<string, unknown>[];
  restock: { asked: number; applied: unknown[]; dismissed: number };
};

async function mockPool(page: Page): Promise<Calls> {
  const data = detail();
  const calls: Calls = {
    patches: [],
    channelPatches: [],
    added: [],
    removed: [],
    previews: [],
    restock: { asked: 0, applied: [], dismissed: 0 },
  };
  let suggestion: Record<string, unknown> | null = null;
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
  await page.route("**/api/admin/live-channels/craft-options", (route) =>
    json(route, {
      collections: [
        {
          id: "l-1",
          title: "Example List",
          item_count: 40,
          source: "list",
          group: "mine",
        },
        {
          id: "l-2",
          title: "Example Course",
          item_count: 12,
          source: "list",
          group: "course",
        },
        {
          id: "c-1",
          title: "Example Collection",
          item_count: 30,
          source: "plex",
        },
      ],
      filter_options: {
        genres: [
          { value: "Mystery", label: "Mystery" },
          { value: "Comedy", label: "Comedy" },
        ],
        decades: [{ value: 1940, label: "1940s" }],
        content_ratings: [{ value: "PG", label: "PG" }],
      },
    }),
  );
  await page.route("**/api/admin/live-studio/**", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace("/api/admin/live-studio", "");
    const method = req.method();
    if (path === "/picker/shows")
      return json(route, {
        shows: [
          {
            rating_key: "sh-a",
            title: "Show A",
            year: 1960,
            genres: ["Comedy"],
            season_count: 3,
            seasons: [1, 2, 3],
            has_specials: false,
            episode_count: 60,
            minutes: 1500,
          },
          {
            rating_key: "sh-b",
            title: "Show B",
            year: 1965,
            genres: ["Comedy"],
            season_count: 2,
            seasons: [1, 2],
            has_specials: true,
            episode_count: 40,
            minutes: 1000,
          },
        ],
        genres: ["Comedy"],
      });
    if (path === "/channels/fn" && method === "GET") return json(route, data);
    if (path === "/channels/fn/curator")
      return json(route, {
        restock_mode: (data.rules as { restock?: string }).restock || "off",
        runs_thin: "Thursday runs thin",
        restock: suggestion,
      });
    if (path === "/channels/fn/restock") {
      calls.restock.asked += 1;
      suggestion = {
        id: "sg-1",
        kind: "restock",
        status: "pending",
        created_at: Date.now() / 1000,
        reason: "Thursday runs thin",
        picked_by: "curator",
        picks: [
          {
            rating_key: "m-1",
            title: "Movie A",
            media_type: "movie",
            year: 1950,
            why: "A quiet one.",
          },
          {
            rating_key: "m-2",
            title: "Movie B",
            media_type: "movie",
            year: 1952,
            why: "Same director.",
          },
        ],
      };
      return json(route, { restock: suggestion });
    }
    if (path === "/suggestions/sg-1/apply") {
      calls.restock.applied.push(req.postDataJSON());
      suggestion = { ...suggestion, status: "applied" };
      return json(route, { ok: true, added: 1 });
    }
    if (path === "/suggestions/sg-1/dismiss") {
      calls.restock.dismissed += 1;
      suggestion = { ...suggestion, status: "dismissed" };
      return json(route, { ok: true });
    }
    if (path === "/channels/fn" && method === "PATCH") {
      const body = req.postDataJSON();
      calls.channelPatches.push(body);
      if (body.rules) data.rules = { ...data.rules, ...body.rules };
      if ("youth_safe" in body) data.youth_safe = body.youth_safe;
      return json(route, { ok: true, job: null });
    }
    if (path === "/channels/fn/preview") {
      calls.previews.push(req.postDataJSON());
      const now = Date.now();
      return json(route, {
        hours: 168,
        airings: [
          airing("a-now", "Movie A", now - 0.25 * HOUR),
          airing("a-next", "Movie B", now + 0.75 * HOUR),
        ],
      });
    }
    if (path === "/channels/fn/sources/probe")
      return json(route, {
        match_count: 24,
        match_minutes: 2400,
        sample: [
          {
            title: "Movie C",
            show_title: "",
            season: null,
            episode: null,
            year: 1946,
          },
        ],
      });
    if (path === "/channels/fn/sources" && method === "POST") {
      const body = req.postDataJSON();
      calls.added.push(body);
      data.sources.push(
        source(`s-new-${calls.added.length}`, body.kind, body.label || "New", {
          position: data.sources.length,
        }),
      );
      return json(route, {
        id: `s-new-${calls.added.length}`,
        match_count: 10,
        match_minutes: 600,
        job: null,
      });
    }
    const m = /^\/channels\/fn\/sources\/([^/]+)$/.exec(path);
    if (m && method === "PATCH") {
      const body = req.postDataJSON();
      calls.patches.push({ id: m[1], body: { ...body } });
      const named: Record<string, number> = { low: 1, normal: 2, high: 4 };
      if (typeof body.weight === "string") body.weight = named[body.weight];
      data.sources = data.sources.map((s) =>
        s.id === m[1]
          ? { ...s, ...body, rules: { ...s.rules, ...(body.rules || {}) } }
          : s,
      );
      return json(route, { ok: true });
    }
    if (m && method === "DELETE") {
      calls.removed.push(m[1]);
      data.sources = data.sources.filter((s) => s.id !== m[1]);
      return json(route, { ok: true });
    }
    return json(route, {});
  });
  return calls;
}

test.describe("Live Studio · Pool", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("the Studio opens on the Pool with shares, rules and the preview", async ({
    page,
  }) => {
    const calls = await mockPool(page);
    await page.goto("/admin/live-channels/studio/fn");
    const studio = page.getByTestId("live-studio");
    await expect(studio).toBeVisible({ timeout: 15000 });
    await expect(
      studio.getByRole("heading", { name: "Example Noir" }),
    ).toBeVisible();
    await expect(page.getByTestId("lsp-src-s-list")).toContainText(
      "Example List",
    );
    // Weights normal (2) and low (1): two thirds and one third of airtime.
    await expect(page.getByTestId("lsp-share-s-list")).toContainText("67%");
    await expect(page.getByTestId("lsp-share-s-show")).toContainText("33%");
    await expect(page.getByTestId("lsp-src-s-show")).toContainText(
      "In order, continuing",
    );

    // The preview pane: three moments with the curator's why.
    const preview = page.getByTestId("lst-preview");
    await expect(preview.getByTestId("lst-moment-now")).toContainText(
      "Movie A",
    );
    await expect(preview.getByTestId("lst-moment-now")).toContainText(
      "A rainy-night pick from the list.",
    );
    expect(calls.previews[0]).toMatchObject({ hours: 168 });

    // Weight change saves straight away.
    await page.getByTestId("lsp-weight-s-show-high").click();
    await expect
      .poll(() => calls.patches.at(-1))
      .toEqual({ id: "s-show", body: { weight: "high" } });
    await expect(page.getByTestId("lsp-share-s-show")).toContainText("67%");

    // Channel rules: order, then the youth cap.
    await page.getByTestId("lsp-order-in_order").click();
    await expect
      .poll(() => calls.channelPatches.at(-1))
      .toEqual({ rules: { order: "in_order" } });
    await page.getByTestId("lsp-youth").selectOption("PG");
    await expect
      .poll(() => calls.channelPatches.at(-1))
      .toMatchObject({ youth_safe: true });
  });

  test("per-source rules and removing a source", async ({ page }) => {
    const calls = await mockPool(page);
    await page.goto("/admin/live-channels/studio/fn/pool");
    await expect(page.getByTestId("lst-pool")).toBeVisible({ timeout: 15000 });
    await page.getByTestId("lsp-rules-s-list").click();
    const rules = page.getByTestId("lsp-src-rules-s-list");
    await expect(rules).toBeVisible();
    await page.getByTestId("lsp-src-order-s-list-newest_first").click();
    await expect
      .poll(() => calls.patches.at(-1))
      .toEqual({
        id: "s-list",
        body: { rules: { order: "newest_first" } },
      });

    await page.getByTestId("lsp-more-s-list").click();
    await page.getByTestId("lsp-remove-s-list").click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: /Remove/ })
      .click();
    await expect.poll(() => calls.removed).toEqual(["s-list"]);
    await expect(page.getByTestId("lsp-src-s-list")).toHaveCount(0);
  });

  test("Add source: lists, shows with a season range, and movies by filter", async ({
    page,
  }) => {
    const calls = await mockPool(page);
    await page.goto("/admin/live-channels/studio/fn");
    await expect(page.getByTestId("lst-pool")).toBeVisible({ timeout: 15000 });

    await page.getByTestId("lsp-add").click();
    const picker = page.getByTestId("lsa");
    await expect(picker).toBeVisible();
    await picker.getByTestId("lsa-list-l-2").click();
    await expect(picker.getByTestId("lsa-summary")).toHaveText(
      "1 list · 12 titles",
    );
    await picker.getByTestId("lsa-add").click();
    await expect
      .poll(() => calls.added.at(-1))
      .toEqual({ kind: "list", ref: "l-2", label: "Example Course" });

    await page.getByTestId("lsp-add").click();
    await picker.getByTestId("lsa-tab-shows").click();
    // Show A is already in the pool (seasons 1–3); add Show B from season 2.
    await picker.getByTestId("lsa-show-sh-b").getByRole("checkbox").check();
    await picker.getByTestId("lsa-from-sh-b").selectOption("2");
    await expect(picker.getByTestId("lsa-summary")).toContainText(
      "1 show · 40 episodes",
    );
    await picker.getByTestId("lsa-add").click();
    await expect
      .poll(() => calls.added.at(-1))
      .toMatchObject({
        kind: "show",
        ref: "sh-b",
        label: "Show B",
        order: "in_order",
        season_from: 2,
      });

    await page.getByTestId("lsp-add").click();
    await picker.getByTestId("lsa-tab-filter").click();
    await picker.getByRole("button", { name: "Mystery" }).click();
    await expect(picker.getByTestId("lsa-summary")).toContainText("24 matches");
    await expect(picker.getByTestId("lsa-sample")).toContainText("Movie C");
    await picker.getByTestId("lsa-add").click();
    await expect
      .poll(() => calls.added.at(-1))
      .toMatchObject({
        kind: "filter",
        media_scope: "movies",
        filters: { genres: ["Mystery"] },
        label: "Mystery",
      });
  });

  test.describe("phone", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test("the preview becomes a dock that opens", async ({ page }) => {
      await mockPool(page);
      await page.goto("/admin/live-channels/studio/fn");
      await expect(page.getByTestId("lst-pool")).toBeVisible({
        timeout: 15000,
      });
      const dock = page.getByTestId("lst-dock");
      await expect(dock).toBeVisible();
      await expect(dock).toContainText("Movie A");
      await expect(page.getByTestId("lst-moment-now")).toBeHidden();
      await dock.click();
      await expect(page.getByTestId("lst-moment-now")).toBeVisible();
    });
  });

  test("Curator restock: mode, ask now, and add only the titles chosen", async ({
    page,
  }) => {
    const calls = await mockPool(page);
    await page.goto("/admin/live-channels/studio/fn/pool");
    const panel = page.getByTestId("lsc-restock");
    await expect(panel).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("lsc-thin")).toContainText(
      "Thursday runs thin",
    );
    await expect(page.getByTestId("lsc-mode-off")).toHaveAttribute(
      "aria-checked",
      "true",
    );

    await page.getByTestId("lsc-mode-suggest").click();
    await expect
      .poll(() =>
        calls.channelPatches.some(
          (p) => (p.rules as { restock?: string })?.restock === "suggest",
        ),
      )
      .toBe(true);
    await expect(page.getByTestId("lsc-mode-suggest")).toHaveAttribute(
      "aria-checked",
      "true",
    );

    await page.getByTestId("lsc-ask").click();
    await expect(page.getByTestId("lsc-pending")).toContainText("A quiet one.");
    await page.getByTestId("lsc-pick-m-2").uncheck();
    await expect(page.getByTestId("lsc-apply")).toHaveText("Add 1 to the pool");
    await page.getByTestId("lsc-apply").click();
    await expect
      .poll(() => calls.restock.applied)
      .toEqual([{ rating_keys: ["m-1"] }]);
    await expect(page.getByTestId("lsc-last")).toBeVisible();
  });

  test("Join holidays: a takeover block each evening, its hours editable", async ({
    page,
  }) => {
    const calls = await mockPool(page);
    await page.goto("/admin/live-channels/studio/fn/pool");
    await expect(page.getByTestId("lsp-channel-rules")).toBeVisible({
      timeout: 15000,
    });
    await page.getByTestId("lsp-holiday").locator("xpath=..").locator(".settings-switch-track").click();
    await expect
      .poll(() => calls.channelPatches.at(-1))
      .toEqual({
        rules: {
          holiday_takeover: { enabled: true, start_min: 1080, end_min: 1320 },
        },
      });
    await page.getByTestId("lsp-holiday-start").fill("19:00");
    await page.getByTestId("lsp-holiday-start").blur();
    await expect
      .poll(() => calls.channelPatches.at(-1))
      .toEqual({
        rules: {
          holiday_takeover: { enabled: true, start_min: 1140, end_min: 1320 },
        },
      });
  });
});
