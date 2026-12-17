import { test, expect, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/** Live Studio · Board (design/boards/live-studio/board.html), mocked app. Placeholder names only. */

const HOUR = 3600_000;

function health(
  state: string,
  label: string,
  notes: { tone: string; text: string }[] = [],
) {
  return {
    state,
    label,
    notes,
    thinnest_day: null,
    repeats: {
      airings: 0,
      repeats: 0,
      repeat_rate: 0,
      repeated_titles: 0,
      min_gap_days: null,
    },
    runtime: { fit: 1, filler_min_per_hour: 0 },
    checked_at_ms: Date.now(),
  };
}

function airing(
  id: string,
  title: string,
  startOffsetH: number,
  extra: Record<string, unknown> = {},
) {
  const start = Date.now() + startOffsetH * HOUR;
  return {
    id,
    starts_at_ms: start,
    ends_at_ms: start + HOUR,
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
    source_id: "s1",
    block_id: null,
    pinned: false,
    why: null,
    ...extra,
  };
}

function channel(
  id: string,
  number: number,
  name: string,
  extra: Record<string, unknown> = {},
) {
  return {
    id,
    number,
    name,
    icon_url: "",
    enabled: true,
    youth_safe: false,
    sort_order: number,
    rules: {},
    look: {},
    source_count: 1,
    sources_brief: [{ kind: "list", label: "Example List" }],
    block_count: 0,
    block_patterns: [],
    programme_until_ms: Date.now() + 14 * 24 * HOUR,
    on_now: airing(`${id}-now`, `${name} Feature`, -0.25),
    up_next: airing(`${id}-next`, `${name} Next`, 0.75),
    tonight: null,
    health: health("ok", "Healthy"),
    job: { state: "idle" },
    ...extra,
  };
}

function fixture() {
  const channels = [
    channel("wx", 1, "Example Weather"),
    channel("fn", 104, "Example Noir", {
      source_count: 5,
      block_count: 2,
      block_patterns: ["feature", "mix"],
      tonight: airing("fn-t", "Movie A", 3, { block_pattern: "feature" }),
    }),
    channel("sm", 105, "Example Morning", {
      source_count: 3,
      sources_brief: [
        { kind: "show", label: "Show A" },
        { kind: "show", label: "Show B" },
        { kind: "show", label: "Show C" },
      ],
      block_count: 1,
      block_patterns: ["pairs"],
    }),
    channel("ns", 106, "Example Night", {
      health: health("warn", "Thin Tuesday", [
        { tone: "warn", text: "Example Night runs thin on Tuesday." },
      ]),
    }),
    channel("dc", 109, "Example Docs", {
      enabled: false,
      on_now: null,
      up_next: null,
      health: health("off", "Off air"),
    }),
  ];
  return {
    channels,
    count: channels.length,
    board: {
      on_air: 4,
      total: 5,
      built_to_ms: Date.now() + 14 * 24 * HOUR,
      next_rebuild_at: "04:00",
      needs_a_look: [
        { tone: "warn", text: "Example Night runs thin on Tuesday." },
      ],
    },
  };
}

type Calls = {
  reorder: unknown[];
  patch: unknown[];
  deleted: string[];
  duplicated: string[];
  rebuildAll: number;
};

async function mockStudio(page: Page, data = fixture()): Promise<Calls> {
  const calls: Calls = {
    reorder: [],
    patch: [],
    deleted: [],
    duplicated: [],
    rebuildAll: 0,
  };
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
    if (path === "/channels" && method === "GET") return json(route, data);
    if (path === "/channels/reorder") {
      const body = req.postDataJSON();
      calls.reorder.push(body);
      const slots = data.channels.map((c) => c.number).sort((a, b) => a - b);
      const byId = new Map(data.channels.map((c) => [c.id, c]));
      data.channels = (body.ids as string[]).map((id, i) => ({
        ...byId.get(id)!,
        number: slots[i],
      }));
      return json(route, { ok: true });
    }
    if (path === "/rebuild-all") {
      calls.rebuildAll += 1;
      return json(route, { started: ["wx", "fn", "sm", "ns"], busy: [] });
    }
    const m = /^\/channels\/([^/]+)(?:\/(\w+))?$/.exec(path);
    if (m) {
      const [, id, action] = m;
      if (!action && method === "PATCH") {
        const body = req.postDataJSON();
        calls.patch.push({ id, ...body });
        data.channels = data.channels.map((c) =>
          c.id === id ? { ...c, ...body } : c,
        );
        return json(route, { ok: true, job: null });
      }
      if (!action && method === "DELETE") {
        calls.deleted.push(id);
        data.channels = data.channels.filter((c) => c.id !== id);
        return json(route, { ok: true });
      }
      if (action === "duplicate") {
        calls.duplicated.push(id);
        return json(route, {
          id: `${id}-copy`,
          number: 110,
          enabled: false,
          job: { state: "running" },
        });
      }
      if (action === "rebuild")
        return json(route, { job: { state: "running" } });
    }
    return json(route, {});
  });
  return calls;
}

test.describe("Live Studio · Board", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("replaces the channel table with every channel, its health and the summary cards", async ({
    page,
  }) => {
    await mockStudio(page);
    await page.goto("/admin/live-channels");
    const board = page.getByTestId("live-studio-board");
    await expect(board).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("live-channels-board-table")).toHaveCount(0);
    await expect(board).toContainText(
      "Your channels. Drag to reorder; the number follows the order.",
    );
    await expect(page.getByTestId("lsb-stats")).toContainText(
      "4 of 5 channels",
    );
    await expect(page.getByTestId("lsb-stats")).toContainText("4:00 AM");
    await expect(page.getByTestId("lsb-needs-a-look")).toContainText(
      "Example Night runs thin on Tuesday.",
    );

    const noir = page.getByTestId("lsb-row-fn");
    await expect(noir).toContainText("Example Noir");
    await expect(noir).toContainText("5 sources · 2 blocks");
    await expect(noir).toContainText("Example Noir Feature");
    await expect(noir).toContainText(/Up next · Example Noir Next · \d+:\d\d/);
    await expect(noir).toContainText(/\d+:\d\d Feature: Movie A/);
    await expect(page.getByTestId("lsb-row-sm")).toContainText(
      "3 shows · Pairs",
    );
    await expect(page.getByTestId("lsb-health-ns")).toHaveText("Thin Tuesday");
    await expect(page.getByTestId("lsb-row-dc")).toContainText("Off air");
    await expect(page.getByTestId("lsb-switch-dc")).not.toBeChecked();
    // The auto logo: initials + number on the channel colour.
    await expect(noir.locator(".lst-logo")).toContainText("EN");
  });

  test("on/off, ⋯ menu (duplicate, delete with confirm) and Rebuild all", async ({
    page,
  }) => {
    const calls = await mockStudio(page);
    await page.goto("/admin/live-channels");
    await expect(page.getByTestId("live-studio-board")).toBeVisible({
      timeout: 15000,
    });

    await page
      .getByTestId("lsb-row-dc")
      .locator("label.settings-switch")
      .click();
    await expect
      .poll(() => calls.patch)
      .toContainEqual({ id: "dc", enabled: true });
    await expect(page.getByTestId("lsb-switch-dc")).toBeChecked();

    await page.getByTestId("lsb-more-sm").click();
    const menu = page.getByTestId("lsb-menu-sm");
    await expect(menu.getByRole("menuitem")).toHaveText([
      /Duplicate$/,
      /Rebuild programme$/,
      /Open in Studio$/,
      /Delete channel$/,
    ]);
    await menu.getByRole("menuitem", { name: "Duplicate" }).click();
    await expect.poll(() => calls.duplicated).toEqual(["sm"]);
    await expect(
      page.getByText("Made a copy on 110, off air until you switch it on."),
    ).toBeVisible();

    await page.getByTestId("lsb-more-dc").click();
    await page.getByTestId("lsb-delete-dc").click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("Delete Example Docs?");
    await dialog.getByRole("button", { name: "Delete channel" }).click();
    await expect.poll(() => calls.deleted).toEqual(["dc"]);
    await expect(page.getByTestId("lsb-row-dc")).toHaveCount(0);

    await page.getByTestId("lsb-rebuild-all").click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Rebuild all" })
      .click();
    await expect.poll(() => calls.rebuildAll).toBe(1);
    await expect(page.getByTestId("lsb-rebuild-all-toast")).toContainText(
      "Rebuilding 4 channels.",
    );
  });

  test("dragging renumbers with Undo; arrow keys on the handle move a channel", async ({
    page,
  }) => {
    const calls = await mockStudio(page);
    await page.goto("/admin/live-channels");
    await expect(page.getByTestId("live-studio-board")).toBeVisible({
      timeout: 15000,
    });

    const handle = page.getByTestId("lsb-handle-ns");
    const target = page.getByTestId("lsb-row-sm");
    await page.getByTestId("lsb-row-dc").scrollIntoViewIfNeeded();
    const from = await handle.boundingBox();
    const to = await target.boundingBox();
    if (!from || !to) throw new Error("rows not laid out");
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
    await page.mouse.down();
    await page.mouse.move(from.x + from.width / 2, to.y + 8, { steps: 8 });
    await page.mouse.up();

    await expect.poll(() => calls.reorder.length).toBe(1);
    expect(calls.reorder[0]).toEqual({
      ids: ["wx", "fn", "ns", "sm", "dc"],
      renumber: true,
    });
    await expect(page.getByTestId("lsb-num-ns")).toHaveText("105");
    await expect(page.getByTestId("lsb-num-sm")).toHaveText("106");
    await expect(page.getByTestId("lsb-reorder-toast")).toContainText(
      "Example Night is now 105 (was 106).",
    );
    await page.getByTestId("lsb-reorder-undo").click();
    await expect.poll(() => calls.reorder.length).toBe(2);
    expect(calls.reorder[1]).toEqual({
      ids: ["wx", "fn", "sm", "ns", "dc"],
      renumber: true,
    });
    await expect(page.getByTestId("lsb-num-ns")).toHaveText("106");

    await page.getByTestId("lsb-handle-fn").focus();
    await page.keyboard.press("ArrowUp");
    await expect.poll(() => calls.reorder.length).toBe(3);
    expect(calls.reorder[2]).toEqual({
      ids: ["fn", "wx", "sm", "ns", "dc"],
      renumber: true,
    });
  });

  test("no channels yet offers to bring today's over", async ({ page }) => {
    let imported = 0;
    const empty = {
      channels: [],
      count: 0,
      board: {
        on_air: 0,
        total: 0,
        built_to_ms: 0,
        next_rebuild_at: "04:00",
        needs_a_look: [],
      },
    };
    await mockStudio(page, empty as unknown as ReturnType<typeof fixture>);
    await page.route("**/api/admin/live-studio/import", async (route) => {
      imported += 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ imported: [{}, {}], skipped: [], built: 2 }),
      });
    });
    await page.goto("/admin/live-channels");
    await expect(page.getByTestId("lsb-empty")).toBeVisible({ timeout: 15000 });
    await page.getByTestId("lsb-import").click();
    await expect.poll(() => imported).toBe(1);
    await expect(page.getByText("Brought over 2 channels.")).toBeVisible();
  });

  test.describe("phone", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test("rows collapse to logo, number + name, on now · health and the switch", async ({
      page,
    }) => {
      await mockStudio(page);
      await page.goto("/admin/live-channels");
      await expect(page.getByTestId("live-studio-board")).toBeVisible({
        timeout: 15000,
      });
      await expect(page.getByText("4 of 5 on air")).toBeVisible();
      const night = page.getByTestId("lsb-row-ns");
      await expect(night).toContainText("Example Night Feature · Thin Tuesday");
      await expect(page.getByTestId("lsb-health-ns")).toBeHidden();
      await expect(page.getByTestId("lsb-switch-ns")).toBeAttached();
      await expect(
        page.getByText("Press and hold a channel to reorder"),
      ).toBeVisible();
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth,
      );
      expect(overflow).toBeLessThanOrEqual(1);
    });
  });
});
