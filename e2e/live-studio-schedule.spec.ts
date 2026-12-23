import { test, expect, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/** Live Studio · Schedule (design/boards/live-studio/schedule.html), mocked app. Placeholder names only. */

function block(
  id: string,
  label: string,
  days: string,
  start_min: number,
  end_min: number,
  pattern: string,
  source_ids: string[],
  feature_source_id = "",
) {
  return {
    id,
    channel_id: "fn",
    label,
    days,
    start_min,
    end_min,
    pattern,
    source_ids,
    feature_source_id,
    position: 0,
  };
}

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
    blocks: [
      block("b-eve", "Evening mix", "1111000", 1200, 1380, "mix", []),
      block(
        "b-fri",
        "Friday Feature",
        "0000100",
        1200,
        1410,
        "feature",
        [],
        "s-list",
      ),
      block("b-sat", "Saturday marathon", "0000010", 480, 780, "marathon", [
        "s-show",
      ]),
    ],
    specials: [],
  };
}

type Calls = {
  added: Record<string, unknown>[];
  patched: { id: string; body: Record<string, unknown> }[];
  deleted: string[];
  previews: Record<string, unknown>[];
};

async function mockSchedule(page: Page): Promise<Calls> {
  const data = detail();
  const calls: Calls = { added: [], patched: [], deleted: [], previews: [] };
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
    if (path === "/channels/fn/preview") {
      calls.previews.push(req.postDataJSON());
      return json(route, {
        hours: 168,
        airings: [airing("a-now", "Movie A", Date.now() - 0.25 * HOUR)],
      });
    }
    if (path === "/channels/fn/blocks" && method === "POST") {
      const body = req.postDataJSON();
      calls.added.push(body);
      const id = `b-new-${calls.added.length}`;
      data.blocks.push({
        ...block(id, "", "0000000", 0, 60, "mix", []),
        ...body,
        id,
      });
      return json(route, { id, job: null });
    }
    const m = /^\/channels\/fn\/blocks\/([^/]+)$/.exec(path);
    if (m && method === "PATCH") {
      const body = req.postDataJSON();
      calls.patched.push({ id: m[1], body });
      data.blocks = data.blocks.map((b) =>
        b.id === m[1] ? { ...b, ...body } : b,
      );
      return json(route, { ok: true });
    }
    if (m && method === "DELETE") {
      calls.deleted.push(m[1]);
      data.blocks = data.blocks.filter((b) => b.id !== m[1]);
      return json(route, { ok: true });
    }
    return json(route, {});
  });
  return calls;
}

test.describe("Live Studio · Schedule", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("the week grid and block list show every block", async ({ page }) => {
    await mockSchedule(page);
    await page.goto("/admin/live-channels/studio/fn/schedule");
    await expect(page.getByTestId("lst-schedule")).toBeVisible({
      timeout: 15000,
    });
    // Evening mix runs Mon–Thu: four segments on the grid.
    for (const day of [0, 1, 2, 3])
      await expect(page.getByTestId(`lss-block-b-eve-${day}`)).toBeVisible();
    await expect(page.getByTestId("lss-block-b-eve-4")).toHaveCount(0);
    await expect(page.getByTestId("lss-block-b-fri-4")).toContainText(
      "Friday Feature",
    );
    const fri = page.getByTestId("lss-row-b-fri");
    await expect(fri).toContainText("Fri");
    await expect(fri).toContainText("8:00–11:30 pm");
    await expect(fri).toContainText("Feature");
    await expect(fri).toContainText("Example List, then pool");
    await expect(page.getByTestId("lss-row-b-sat")).toContainText(
      "8:00 am–1:00 pm",
    );
    await expect(page.getByTestId("lss-row-b-sat")).toContainText("Show A");
    await expect(page.getByTestId("lss-row-b-eve")).toContainText("Mon–Thu");
  });

  test("drawing on Sunday from 8 to 10 pm opens the editor; Done saves the block", async ({
    page,
  }) => {
    const calls = await mockSchedule(page);
    await page.goto("/admin/live-channels/studio/fn/schedule");
    await expect(page.getByTestId("lst-schedule")).toBeVisible({
      timeout: 15000,
    });
    const lane = page.getByTestId("lss-day-6").locator(".lss-lane");
    await lane.scrollIntoViewIfNeeded();
    const box = (await lane.boundingBox())!;
    const at = (minute: number) => box.x + (minute / 1440) * box.width;
    const y = box.y + box.height / 2;
    await page.mouse.move(at(20 * 60 + 3), y);
    await page.mouse.down();
    await page.mouse.move(at(21 * 60), y, { steps: 4 });
    await expect(page.getByTestId("lss-drawing")).toBeVisible();
    await page.mouse.move(at(22 * 60 - 4), y, { steps: 4 });
    await page.mouse.up();

    const editor = page.getByTestId("lss-editor");
    await expect(editor).toBeVisible();
    await expect(page.getByTestId("lss-start")).toHaveValue("20:00");
    await expect(page.getByTestId("lss-end")).toHaveValue("22:00");
    await expect(page.getByTestId("lss-dayp-6")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await page.getByTestId("lss-name").fill("Sunday pairs");
    await page.getByTestId("lss-pattern-pairs").click();
    await expect(editor).toContainText(
      "Two episodes of a show, then the next show.",
    );
    await page.getByTestId("lss-src-s-list").click();
    await page.getByTestId("lss-src-s-show").click();
    // The preview shows the draft block before it is saved.
    await expect
      .poll(() => JSON.stringify(calls.previews.at(-1) || {}))
      .toContain("Sunday pairs");
    await expect(page.getByTestId("lst-preview-draft")).toBeVisible();
    await page.getByTestId("lss-done").click();
    await expect
      .poll(() => calls.added.at(-1))
      .toMatchObject({
        days: "0000001",
        start_min: 1200,
        end_min: 1320,
        pattern: "pairs",
        source_ids: ["s-list", "s-show"],
        label: "Sunday pairs",
      });
    await expect(editor).toHaveCount(0);
    await expect(page.getByTestId("lss-list")).toContainText("Sunday pairs");
  });

  test("the block list edits by keyboard: feature source, then delete", async ({
    page,
  }) => {
    const calls = await mockSchedule(page);
    await page.goto("/admin/live-channels/studio/fn/schedule");
    await expect(page.getByTestId("lst-schedule")).toBeVisible({
      timeout: 15000,
    });
    await page.getByTestId("lss-more-b-eve").focus();
    await page.keyboard.press("Enter");
    await page.getByTestId("lss-edit-b-eve").click();
    await expect(page.getByTestId("lss-editor")).toBeVisible();
    await page.getByTestId("lss-pattern-feature").click();
    await page.getByTestId("lss-feature-from").selectOption("s-list");
    await page.getByTestId("lss-then").selectOption("s-show");
    await page.getByTestId("lss-done").click();
    await expect
      .poll(() => calls.patched.at(-1))
      .toMatchObject({
        id: "b-eve",
        body: {
          pattern: "feature",
          feature_source_id: "s-list",
          source_ids: ["s-show"],
        },
      });

    await page.getByTestId("lss-more-b-sat").click();
    await page.getByTestId("lss-delete-b-sat").click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete block" })
      .click();
    await expect.poll(() => calls.deleted).toEqual(["b-sat"]);
    await expect(page.getByTestId("lss-row-b-sat")).toHaveCount(0);
  });

  test.describe("phone", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true });

    test("one day at a time, and Add block opens a sheet", async ({ page }) => {
      const calls = await mockSchedule(page);
      await page.goto("/admin/live-channels/studio/fn/schedule");
      await expect(page.getByTestId("lss-phone")).toBeVisible({
        timeout: 15000,
      });
      await expect(page.getByTestId("lss-grid")).toBeHidden();
      await page.getByRole("tab", { name: "Saturday" }).click();
      await expect(page.getByTestId("lss-phone")).toContainText(
        "1 block · rest is all-day Mix",
      );
      await expect(page.getByTestId("lss-phone-block-b-sat")).toContainText(
        "Saturday marathon",
      );
      await page.getByTestId("lss-add-phone").click();
      await expect(page.getByTestId("lss-editor")).toBeVisible();
      await expect(page.getByTestId("lss-dayp-5")).toHaveAttribute(
        "aria-pressed",
        "true",
      );
      await page.getByTestId("lss-done").click();
      await expect
        .poll(() => calls.added.at(-1))
        .toMatchObject({ days: "0000010", start_min: 1200, end_min: 1320 });
    });
  });
});
