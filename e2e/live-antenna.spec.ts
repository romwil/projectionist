import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

/**
 * Live · Antenna (design/specs/live-antenna.md): the source filter, source icons,
 * broadcast numbers, the no-guide cell, F, and the both-tuners-busy sheet.
 * Made-up call signs only (KAAA, WBBB): never a real market's.
 */
const now = Math.floor(Date.now() / 1000);
const t0 = Math.floor(now / 1800) * 1800;

function station(id: string, number: number, name: string) {
  return {
    id,
    name,
    number,
    source: "projectionist",
    number_display: String(number),
    sort_key: [number, 0],
    programs: [
      { title: `${name} early`, start: t0 - 600, stop: t0 + 3600 },
      { title: `${name} late`, start: t0 + 3600, stop: t0 + 7200 },
    ],
  };
}

function antenna(major: number, minor: number, name: string, programs?: unknown[]) {
  return {
    id: `ota:dev-1:${major}.${minor}`,
    name,
    number: major,
    number_display: `${major}.${minor}`,
    sort_key: [major, minor],
    source: "ota",
    affiliate: "ABC",
    programs: programs ?? [
      { title: "[Program]", start: t0 - 600, stop: t0 + 1800 },
      { title: "[Local news]", start: t0 + 1800, stop: t0 + 7200 },
    ],
  };
}

const MIXED = [
  station("ch-2", 2, "Saturday Matinee"),
  antenna(3, 1, "KAAA"),
  station("ch-4", 4, "Noir Nights"),
  antenna(6, 1, "WBBB"),
  antenna(6, 2, "WBBB-2", [
    { title: "Live broadcast", start: t0 - 600, stop: t0 + 6 * 3600, is_live_broadcast: true },
  ]),
];

async function mockGuide(page: Page, channels: unknown[]) {
  await page.route("**/api/live-channels/guide**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ enabled: true, ready: true, generated_at: now, window_seconds: 6 * 3600, channels }),
    });
  });
}

test.describe("Live · Antenna (mocked)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
    await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  });

  test("filter, icons, broadcast numbers and the no-guide cell", async ({ page }) => {
    await mockGuide(page, MIXED);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/live?mode=guide");

    const filter = page.getByTestId("live-source-filter");
    await expect(filter).toBeVisible({ timeout: 15_000 });
    await expect(filter).toHaveAttribute("role", "group");
    // Weather is appended as a Projectionist channel.
    await expect(page.getByTestId("live-source-filter-ota")).toHaveAttribute("aria-label", "Antenna channels, 3");
    await expect(page.getByTestId("live-source-filter-all")).toHaveAttribute("aria-pressed", "true");

    const rail = page.locator(".live-guide-rail");
    await expect.poll(async () => Math.round((await rail.boundingBox())!.width)).toBe(200);
    await expect(page.getByTestId("live-row-source-icon").first()).toBeVisible();
    await expect(page.getByTestId("live-guide-station").nth(1)).toContainText("3.1");
    await expect(page.getByTestId("live-guide-station").nth(1)).toHaveAttribute(
      "aria-label",
      /Antenna channel 3\.1 KAAA/,
    );

    if (process.env.ANTENNA_SHOTS) await page.screenshot({ path: `${process.env.ANTENNA_SHOTS}/desktop.png` });
    const noGuide = page.getByTestId("live-cell-no-guide");
    await expect(noGuide).toContainText("Live broadcast");
    await expect(noGuide).toContainText("No guide for this channel");

    await page.getByTestId("live-source-filter-ota").click();
    await expect(page.getByTestId("live-guide-station")).toHaveCount(3);

    // F cycles: Antenna → All → Projectionist.
    await page.locator("body").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("f");
    await expect(page.getByTestId("live-source-filter-all")).toHaveAttribute("aria-pressed", "true");
    await page.keyboard.press("f");
    await expect(page.getByTestId("live-source-filter-projectionist")).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("live-row-source-icon").first()).toHaveAttribute("data-source", "projectionist");

    // Kept across a reload.
    await page.reload();
    await expect(page.getByTestId("live-source-filter-projectionist")).toHaveAttribute("aria-pressed", "true", {
      timeout: 15_000,
    });
  });

  test("tuner strip shows real tuner use under the guide", async ({ page }) => {
    await mockGuide(page, MIXED);
    await page.route("**/api/live/tuners", (route: Route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          strip: {
            tuners: [
              { id: "t1", label: "HDHomeRun", state: "active", detail: "1 of 2 · 6.1" },
              { id: "t2", label: "Tvheadend", state: "error", detail: "Offline" },
            ],
            epg: { until: now + 3 * 86400, without_guide: 1, state: "warn" },
          },
        }),
      }),
    );
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/live?mode=guide");
    const strip = page.getByTestId("live-tuner-strip");
    await expect(strip).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("live-tuner-cell")).toHaveCount(2);
    await expect(page.getByTestId("live-tuner-cell").first()).toHaveAttribute("data-state", "active");
    await expect(strip).toContainText("HDHomeRun · 1 of 2 · 6.1");
    await expect(strip).toContainText("Tvheadend · Offline");
    await expect(page.getByTestId("live-tuner-epg")).toContainText("1 channel without");
  });

  test("phone: the filter is one 44 px row that never wraps at 320 px", async ({ page }) => {
    await mockGuide(page, MIXED);
    await page.setViewportSize({ width: 320, height: 700 });
    await page.goto("/live?mode=guide");
    const filter = page.getByTestId("live-source-filter");
    await expect(filter).toBeVisible({ timeout: 15_000 });
    if (process.env.ANTENNA_SHOTS) await page.screenshot({ path: `${process.env.ANTENNA_SHOTS}/phone-320.png` });
    await expect.poll(async () => Math.round((await filter.boundingBox())!.height)).toBe(44);
    const tops = await page
      .locator('[data-testid^="live-source-filter-"]')
      .evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
  });

  test("no antenna channels: no filter, the approved 170 px column", async ({ page }) => {
    await mockGuide(page, [station("ch-2", 2, "Saturday Matinee"), station("ch-4", 4, "Noir Nights")]);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/live?mode=guide");
    await expect(page.getByTestId("live-guide-station").first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("live-source-filter")).toHaveCount(0);
    await expect(page.getByTestId("live-row-source-icon")).toHaveCount(0);
    await expect(page.getByTestId("live-tuner-strip")).toHaveCount(0);
    const rail = page.locator(".live-guide-rail");
    await expect.poll(async () => Math.round((await rail.boundingBox())!.width)).toBe(170);
  });

  test("both tuners busy: the join sheet", async ({ page }) => {
    const busy = antenna(12, 1, "KCCC");
    await mockGuide(page, [...MIXED, busy]);
    await page.route("**/api/live-channels/tune", async (route: Route) => {
      const body = JSON.parse(route.request().postData() || "{}");
      if (body.channel_id === busy.id) {
        await route.fulfill({
          status: 409,
          contentType: "application/json",
          body: JSON.stringify({
            detail: {
              code: "tuners_busy",
              message: "All antenna tuners are in use.",
              on_now: ["ota:dev-1:6.1", "ota:dev-1:3.1"],
              watching: { "ota:dev-1:6.1": 2, "ota:dev-1:3.1": 1 },
            },
          }),
        });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`/live?channel=${encodeURIComponent(busy.id)}&mode=watch`);

    const sheet = page.getByTestId("live-tuners-busy");
    await expect(sheet).toBeVisible({ timeout: 15_000 });
    await expect(sheet).toHaveAttribute("aria-modal", "true");
    await expect(sheet).toContainText("Both antenna tuners are in use");
    await expect(sheet).toContainText("12.1 needs a free tuner.");
    await expect(sheet).toContainText("WBBB · 2 watching");
    await expect(page.getByTestId("live-tuners-busy-join").first()).toBeFocused();
    if (process.env.ANTENNA_SHOTS) await page.screenshot({ path: `${process.env.ANTENNA_SHOTS}/busy.png` });
  });

  test("changing channel tunes once, and never back to the old channel", async ({ page }) => {
    await mockGuide(page, MIXED);
    const tuned: string[] = [];
    await page.route("**/api/live-channels/tune", async (route: Route) => {
      tuned.push(String(route.request().postDataJSON()?.channel_id));
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });
    await page.goto("/live?channel=ch-2&mode=watch");
    await expect.poll(() => tuned).toEqual(["ch-2"]);
    tuned.length = 0;
    await page.getByTestId("live-osd-ch-down").click();
    await expect(page).not.toHaveURL(/channel=ch-2(&|$)/);
    await page.waitForTimeout(1000);
    expect(tuned).toHaveLength(1);
    expect(tuned[0]).not.toBe("ch-2");
  });

  test("leaving the page gives the tuner back (pagehide)", async ({ page }) => {
    const ch = antenna(6, 1, "WBBB");
    await mockGuide(page, [...MIXED, ch]);
    await page.route("**/api/live-channels/tune", (route: Route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ session_id: "s-1", token: "t-1", stream_url: "/api/live-ota/streams/s-1/t-1/index.m3u8" }),
      }),
    );
    // Playwright no longer reports a request sent while the page unloads, so record
    // the call itself. keepalive is what lets it outlive the page.
    await page.addInitScript(() => {
      const send = window.fetch;
      window.fetch = (input, init) => {
        if (String(input).includes("/leave")) {
          const { method, body, keepalive } = init ?? {};
          sessionStorage.setItem("test:leave", JSON.stringify({ url: String(input), method, body, keepalive }));
        }
        return send(input, init);
      };
    });
    await page.goto(`/live?channel=${encodeURIComponent(ch.id)}&mode=watch`);
    await expect.poll(() => page.evaluate(() => document.querySelector("video") !== null)).toBe(true);
    // A full navigation skips React cleanup; only pagehide can return the tuner.
    await page.waitForTimeout(500);
    await page.goto("/explore");
    const leave = await page.evaluate(() => JSON.parse(sessionStorage.getItem("test:leave") ?? "null"));
    expect(leave).toEqual({
      url: "/api/live-ota/streams/s-1/leave",
      method: "POST",
      body: JSON.stringify({ token: "t-1" }),
      keepalive: true,
    });
  });
});
