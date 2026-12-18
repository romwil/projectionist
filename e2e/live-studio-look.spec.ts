import { test, expect, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/** Live Studio · Look & health (design/boards/live-studio/look-health.html), mocked app. Placeholder names only. */

const HOUR = 3600_000;

function detail(overrides: Record<string, unknown> = {}) {
  return {
    id: "fn",
    number: 104,
    name: "Example Noir",
    icon_url: "",
    enabled: true,
    youth_safe: false,
    sort_order: 104,
    rules: { order: "shuffle", no_repeat_days: 14 },
    look: { colour: 1 },
    source_count: 1,
    sources_brief: [],
    block_count: 0,
    block_patterns: [],
    programme_until_ms: Date.now() + 14 * 24 * HOUR,
    on_now: null,
    up_next: null,
    tonight: null,
    health: {
      state: "warn",
      label: "1 to fix",
      notes: [
        { tone: "err", text: "2 titles on Example List aren't in Plex." },
        { tone: "warn", text: "Thursday is thin." },
      ],
      thinnest_day: {
        day: "Thursday",
        date: "2026-12-24",
        new_ms: 580 * 60000,
        day_ms: 24 * HOUR,
        thin: true,
      },
      repeats: {
        airings: 100,
        repeats: 4,
        repeat_rate: 0.04,
        repeated_titles: 2,
        min_gap_days: 9,
      },
      runtime: { fit: 0.96, filler_min_per_hour: 2.4 },
      checked_at_ms: Date.now() - HOUR,
    },
    job: { state: "idle" },
    sources: [],
    blocks: [],
    specials: [],
    ...overrides,
  };
}

type Calls = {
  patches: Record<string, unknown>[];
  removed: string[][];
  requested: string[][];
  tuneupApplied: number;
};

async function mockLook(page: Page, opts: { seerr: boolean }): Promise<Calls> {
  const data = detail();
  const calls: Calls = {
    patches: [],
    removed: [],
    requested: [],
    tuneupApplied: 0,
  };
  let tuneupStatus = "pending";
  let missing = [
    {
      item_id: "i-1",
      list_id: "l-1",
      source_id: "s-list",
      source_label: "Example List",
      title: "Missing Movie A",
      media_type: "movie",
      tmdb_id: 7001,
      can_remove: true,
    },
    {
      item_id: "i-2",
      list_id: "l-1",
      source_id: "s-list",
      source_label: "Example List",
      title: "Missing Movie B",
      media_type: "movie",
      tmdb_id: 7002,
      can_remove: true,
    },
  ];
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
    const path = new URL(req.url()).pathname.replace(
      "/api/admin/live-studio",
      "",
    );
    const method = req.method();
    if (path === "/channels/fn" && method === "GET") return json(route, data);
    if (path === "/channels/fn/curator")
      return json(route, {
        restock_mode: "off",
        runs_thin: null,
        restock: null,
        week: { aired: 10, watched: 4 },
        tuneup: {
          id: "tu-1",
          kind: "tuneup",
          status: tuneupStatus,
          created_at: Date.now() / 1000,
          lines: [
            "Play more Example List: Tuned in to 4 of 5 airings, the channel's best.",
          ],
        },
      });
    if (path === "/suggestions/tu-1/apply") {
      calls.tuneupApplied += 1;
      tuneupStatus = "applied";
      return json(route, { ok: true, added: 0, changed: 1 });
    }
    if (path === "/channels/fn" && method === "PATCH") {
      const body = req.postDataJSON() as Record<string, unknown>;
      calls.patches.push(body);
      if (body.look)
        data.look = { ...data.look, ...(body.look as Record<string, unknown>) };
      if (typeof body.number === "number") data.number = body.number;
      if (body.rules)
        data.rules = {
          ...data.rules,
          ...(body.rules as Record<string, unknown>),
        };
      return json(route, { ok: true, job: null });
    }
    if (path === "/channels/fn/look-health")
      return json(route, {
        missing,
        seerr: opts.seerr,
        filler: {
          configured: true,
          folders: [
            { name: "commercials", mounted: true, clips: 120, minutes: 900 },
            { name: "bumpers", mounted: true, clips: 12, minutes: 4 },
          ],
          trailers: { available: true, clips: 30 },
        },
      });
    if (path === "/channels/fn/insights")
      return json(route, {
        days: 30,
        tunes: 9,
        members: [
          { user_id: "u-1", name: "Member One", programmes: 6, last_at_ms: 0 },
          { user_id: "u-2", name: "Member Two", programmes: 3, last_at_ms: 0 },
        ],
        by_hour: Array.from({ length: 24 }, (_, h) =>
          h === 21 ? 5 : h === 20 ? 4 : 0,
        ),
        by_day: [1, 1, 1, 1, 3, 1, 1],
        stayed: { rate: 0.62, counted: 8 },
        dayparts: [],
        leave_line: "Late nights lose the most viewers after a programme ends.",
        top: [{ title: "Show A", viewers: 2 }],
      });
    if (path === "/channels/fn/missing/remove") {
      const ids = (req.postDataJSON() as { item_ids: string[] }).item_ids;
      calls.removed.push(ids);
      missing = missing.filter((m) => !ids.includes(m.item_id));
      return json(route, { removed: ids, job: null });
    }
    if (path === "/channels/fn/missing/request") {
      const ids = (req.postDataJSON() as { item_ids: string[] }).item_ids;
      calls.requested.push(ids);
      return json(route, { requested: ids, failed: [] });
    }
    if (path === "/channels/fn/preview")
      return json(route, { hours: 168, airings: [] });
    if (path === "/channels/fn/programme")
      return json(route, { from: 0, to: 0, airings: [], locked_until_ms: 0 });
    if (path === "/channels") return json(route, { channels: [data] });
    return json(route, {});
  });
  return calls;
}

test.describe("Live Studio · Look & health", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("identity edits save and the guide preview follows", async ({
    page,
  }) => {
    const calls = await mockLook(page, { seerr: false });
    await page.goto("/admin/live-channels/studio/fn/look");
    await expect(page.getByTestId("lst-look")).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("lsl-guide")).toContainText("Example Noir");

    await page.getByTestId("lsl-colour-3").click();
    await expect
      .poll(() =>
        calls.patches.some(
          (p) => (p.look as { colour?: number })?.colour === 3,
        ),
      )
      .toBe(true);

    await page.getByTestId("lsl-logotext").fill("nr");
    await page.getByTestId("lsl-logotext").press("Enter");
    await expect
      .poll(() =>
        calls.patches.some(
          (p) => (p.look as { logo_text?: string })?.logo_text === "NR",
        ),
      )
      .toBe(true);
    await expect(page.getByTestId("lsl-logo")).toContainText("NR");

    await page.getByTestId("lsl-number").fill("12");
    await expect(page.getByTestId("lsl-guide")).toContainText("12");
    await page.getByTestId("lsl-number").press("Enter");
    await expect
      .poll(() => calls.patches.some((p) => p.number === 12))
      .toBe(true);
  });

  test("between programmes: station IDs, filler folders and trailers, breaks, quarter hour", async ({
    page,
  }) => {
    const calls = await mockLook(page, { seerr: false });
    const rules = (key: string) =>
      calls.patches
        .map((p) => (p.rules as Record<string, unknown> | undefined)?.[key])
        .filter((v) => v !== undefined);
    await page.goto("/admin/live-channels/studio/fn/look");
    await expect(page.getByTestId("lsl-filler")).toContainText("commercials");
    await expect(page.getByTestId("lsl-filler")).toContainText(
      "120 clips · 900 min",
    );
    await expect(page.getByTestId("lst-look")).not.toContainText("Coming soon");

    // Station IDs: off by default; on, then once an hour. The card previews the logo and name.
    const ident = page.getByRole("switch", { name: "Station IDs" });
    await expect(ident).not.toBeChecked();
    await expect(page.getByTestId("lsl-ident-card")).toContainText(
      "Example Noir",
    );
    await page
      .getByTestId("lsl-ident")
      .locator(".settings-switch-track")
      .click();
    await expect
      .poll(() => rules("station_ids"))
      .toContainEqual({ enabled: true, every: "programme" });
    await page.getByTestId("lsl-ident-hour").click();
    await expect
      .poll(() => rules("station_ids"))
      .toContainEqual({ enabled: true, every: "hour" });

    // Filler: drop a folder (the rest stay chosen), add the trailers, then card only.
    await page.getByTestId("lsl-folder-bumpers").click();
    await expect
      .poll(() => rules("filler"))
      .toContainEqual({
        mode: "clips",
        folders: ["commercials"],
        trailers: false,
      });
    await page.getByTestId("lsl-trailers").click();
    await expect
      .poll(() => rules("filler"))
      .toContainEqual({
        mode: "clips",
        folders: ["commercials"],
        trailers: true,
      });
    await page
      .getByTestId("lsl-filler-on")
      .locator(".settings-switch-track")
      .click();
    await expect
      .poll(() => rules("filler"))
      .toContainEqual({
        mode: "card",
        folders: ["commercials"],
        trailers: true,
      });
    await expect(page.getByTestId("lsl-trailers")).toBeDisabled();

    // Breaks: Classic TV, then back to none (null resets the rule).
    await page.getByTestId("lsl-breaks-classic").click();
    await expect.poll(() => rules("breaks")).toContain("classic");
    await expect(page.getByTestId("lst-look")).toContainText(
      "about every 9 minutes",
    );
    await page.getByTestId("lsl-breaks-none").click();
    await expect.poll(() => rules("breaks")).toContain(null);

    const sw = page.getByRole("switch", { name: "Start on the quarter hour" });
    await expect(sw).toBeChecked();
    await page.getByTestId("lsl-quarter").click();
    await expect
      .poll(() =>
        calls.patches.some(
          (p) => (p.rules as { pad_max_ms?: number })?.pad_max_ms === 0,
        ),
      )
      .toBe(true);
  });

  test("who can watch: everyone, or chosen members", async ({ page }) => {
    const calls = await mockLook(page, { seerr: false });
    await page.route("**/api/users", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          items: [
            { id: "owner-1", display_name: "Owner", role: "owner" },
            { id: "u-1", display_name: "Member One", role: "member" },
            {
              id: "u-2",
              display_name: "Member Two",
              role: "member",
              is_youth: true,
            },
          ],
          count: 3,
        }),
      }),
    );
    const audience = () =>
      calls.patches
        .map((p) => (p.rules as Record<string, unknown> | undefined)?.audience)
        .filter((v) => v !== undefined);
    await page.goto("/admin/live-channels/studio/fn/look");
    await expect(page.getByTestId("lsl-audience-line")).toContainText(
      "Everyone in the household",
    );
    await page.getByTestId("lsl-audience-chosen").click();
    await expect.poll(audience).toContainEqual({ user_ids: [] });
    await expect(page.getByTestId("lsl-audience-line")).toContainText(
      "Only owners",
    );
    await expect(page.getByTestId("lsl-audience-members")).not.toContainText(
      "Owner",
    );
    await expect(page.getByTestId("lsl-audience-u-2")).toBeDisabled();
    await page.getByTestId("lsl-audience-u-1").click();
    await expect.poll(audience).toContainEqual({ user_ids: ["u-1"] });
    await expect(page.getByTestId("lsl-audience-line")).toContainText(
      "Owners and Member One can watch it",
    );
    await page.getByTestId("lsl-audience-everyone").click();
    await expect.poll(audience).toContain(null);
  });

  test("viewing shows who watches, when, and where they leave", async ({
    page,
  }) => {
    await mockLook(page, { seerr: false });
    await page.goto("/admin/live-channels/studio/fn/look");
    const card = page.getByTestId("lsl-viewing");
    await expect(card).toContainText("Last 30 days");
    await expect(page.getByTestId("lsl-who")).toContainText("Member One");
    await expect(page.getByTestId("lsl-who")).toContainText("6 programmes");
    await expect(page.getByTestId("lsl-hours").locator("span")).toHaveCount(24);
    await expect(page.getByTestId("lsl-busiest")).toHaveText(
      "Busiest around 9 pm.",
    );
    await expect(page.getByTestId("lsl-stayed")).toContainText(
      "62% stay for the next programme (of 8).",
    );
    await expect(page.getByTestId("lsl-stayed")).toContainText("Late nights");
    await expect(page.getByTestId("lsl-top")).toContainText("2 viewers");
  });

  test("health lists missing titles and removes them from the list without Seerr", async ({
    page,
  }) => {
    const calls = await mockLook(page, { seerr: false });
    await page.goto("/admin/live-channels/studio/fn/look");
    await expect(page.getByTestId("lsl-health")).toContainText(
      "1 to fix · 1 to watch",
    );
    await expect(page.getByTestId("lsl-thin")).toContainText("Thursday");
    await expect(page.getByTestId("lsl-thin")).toContainText("9 h 40 m");
    await expect(page.getByTestId("lsl-repeats")).toContainText("4%");
    await expect(page.getByTestId("lsl-missing")).toContainText(
      "Missing Movie A, Missing Movie B",
    );
    await expect(page.getByTestId("lsl-request")).toHaveCount(0);
    await page.getByTestId("lsl-remove").click();
    await expect.poll(() => calls.removed).toEqual([["i-1", "i-2"]]);
    await expect(page.getByTestId("lsl-missing")).toContainText(
      "Every title on the channel’s lists is in the library.",
    );
  });

  test("with Seerr connected, Request missing asks for every missing title", async ({
    page,
  }) => {
    const calls = await mockLook(page, { seerr: true });
    await page.goto("/admin/live-channels/studio/fn/look");
    await page.getByTestId("lsl-request").click();
    await expect.poll(() => calls.requested).toEqual([["i-1", "i-2"]]);
    await expect(page.getByText("Asked Seerr for 2 titles.")).toBeVisible();
  });

  test("the weekly tune-up shows the week's watching and applies in one tap", async ({
    page,
  }) => {
    const calls = await mockLook(page, { seerr: false });
    await page.goto("/admin/live-channels/studio/fn/look");
    const card = page.getByTestId("lsl-tuneup");
    await expect(card).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("lsl-week")).toHaveText(
      "This week: tuned in to 4 of 10 airings",
    );
    await expect(card).toContainText("Play more Example List");
    await page.getByTestId("lsl-tuneup-apply").click();
    await expect.poll(() => calls.tuneupApplied).toBe(1);
    await expect(card).toContainText("Last week’s tune-up is applied");
  });
});
