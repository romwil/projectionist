import { expect, test, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/**
 * Admin · Live · Antenna (design/specs/live-antenna.md): the tab, lineup editor,
 * tuner card, guide card and Find a tuner. Mocked; made-up call signs and
 * documentation addresses (192.0.2.x) only.
 */
const now = Math.floor(Date.now() / 1000);

function src(extra: Record<string, unknown> = {}) {
  return {
    tuner_id: "t1",
    tuner_name: "HDHomeRun",
    guide_number: "6.1",
    state: "present",
    tuner_enabled: true,
    video_codec: "mpeg2video",
    audio_codec: "ac3",
    is_hd: true,
    last_signal: 92,
    ...extra,
  };
}

const CHANNELS = [
  {
    id: "ota:1",
    display_number: "6.1",
    sort_key: [6, 1],
    name: "KAAA",
    enabled: true,
    state: "ok",
    sources: [src()],
    guide: { provider_id: "psip", until: now + 20 * 3600, via: "psip" },
  },
  {
    id: "ota:2",
    display_number: "6.2",
    sort_key: [6, 2],
    name: "KAAA-2",
    enabled: true,
    state: "ok",
    sources: [src({ guide_number: "6.2", is_hd: false, last_signal: 40 })],
    guide: null,
  },
  {
    id: "ota:3",
    display_number: "10.1",
    sort_key: [10, 1],
    name: "WBBB",
    enabled: false,
    state: "ok",
    sources: [src({ guide_number: "10.1" })],
    guide: { provider_id: "psip", until: now + 20 * 3600, via: "psip" },
  },
];

async function mockAntenna(page: Page, { tuners = true } = {}) {
  const patches: unknown[] = [];
  await page.route("**/api/settings", async (route: Route) => {
    if (route.request().method() !== "GET") return route.continue();
    const resp = await route.fetch();
    const body = await resp.json();
    body.features = { ...(body.features || {}), live_channels_enabled: true, live_ota_enabled: true };
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  });
  const json = (route: Route, body: unknown) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  await page.route("**/api/admin/live-ota/tuners", (route) =>
    json(route, {
      tuners: tuners
        ? [
            {
              id: "t1",
              name: "HDHomeRun",
              driver: "hdhomerun",
              base_url: "http://192.0.2.40",
              tuner_count: 2,
              status: "online",
              enabled: true,
              last_scan_at: now - 3600,
              scan: null,
            },
          ]
        : [],
    }),
  );
  await page.route("**/api/admin/live-ota/channels", async (route) => {
    if (route.request().method() === "PATCH") {
      patches.push(JSON.parse(route.request().postData() || "[]"));
      return json(route, { changed: 1 });
    }
    return json(route, { channels: CHANNELS, number_clashes: [], counts: { total: 3 } });
  });
  await page.route("**/api/admin/live-ota/streams", (route) =>
    json(route, {
      streams: [{ id: "s1", channel_id: "ota:1", tuner_id: "t1", guide_number: "6.1", qualities: ["high", "medium"], viewers: [{}, {}] }],
      encoders: 2,
      psip_sweep: { enabled: true, running: false },
    }),
  );
  await page.route("**/api/admin/live-ota/settings", (route) => json(route, { live_ota: { cloud_discovery: false } }));
  await page.route("**/api/admin/live-ota/discover", (route) => json(route, { job_id: "j1", running: true }));
  await page.route("**/api/admin/live-ota/discover/j1", (route) =>
    json(route, {
      job_id: "j1",
      running: false,
      methods: ["broadcast", "sweep"],
      cidrs: ["192.0.2.0/24"],
      devices: [
        { ip: "192.0.2.40", device_id: "ABCD1234", model: "HDHR5-2US", name: "HDHomeRun", tuner_count: 2, kind: "hdhomerun", firmware: "20250101", adopted: false },
      ],
      notes: [],
      error: "",
    }),
  );
  return patches;
}

test.describe("Admin · Live · Antenna (mocked)", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("lineup editor, tuner card and guide card", async ({ page }) => {
    const patches = await mockAntenna(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/admin/live-channels");
    await page.getByTestId("admin-live-tab-antenna").click();
    await expect(page).toHaveURL(/tab=antenna/);

    const lineup = page.getByTestId("admin-antenna-lineup");
    await expect(lineup).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("admin-antenna-row")).toHaveCount(3);
    await expect(lineup).toContainText("No guide");
    await expect(lineup).toContainText("Broadcast (PSIP)");
    await expect(lineup).toContainText("HD · MPEG-2 · AC-3");
    await expect(lineup).toContainText("Showing 3 of 3 · sorted by number");

    await lineup.getByRole("button", { name: "No guide 1" }).click();
    await expect(page.getByTestId("admin-antenna-row")).toHaveCount(1);
    await lineup.getByRole("button", { name: "All 3" }).click();

    await lineup.getByRole("button", { name: "Turn off subchannels" }).click();
    await expect.poll(() => patches.length).toBe(1);
    expect(patches[0]).toEqual([{ id: "ota:2", enabled: false }]);

    await page.getByRole("button", { name: "KAAA-2" }).click();
    const input = page.getByLabel("Name for 6.2");
    await input.fill("Kids");
    await input.press("Enter");
    await expect.poll(() => patches.length).toBe(2);
    expect(patches[1]).toEqual([{ id: "ota:2", name: "Kids" }]);

    const tuner = page.getByTestId("admin-antenna-tuner-card");
    await expect(tuner).toContainText("Online");
    await expect(tuner).toContainText("192.0.2.40");
    await expect(tuner).toContainText("1 of 2 · 6.1 · High + Medium");
    await expect(page.getByTestId("admin-antenna-guide-card")).toContainText("Broadcast guide (PSIP)");
    if (process.env.ANTENNA_SHOTS) {
      await page.waitForTimeout(1500);
      await page.screenshot({ path: `${process.env.ANTENNA_SHOTS}/admin.png` });
    }
  });

  test("tuner card: live signal per busy tuner, offline note, Check now", async ({ page }) => {
    await mockAntenna(page);
    let online = true;
    let checked = 0;
    await page.route("**/api/admin/live-ota/health", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          tuners: {
            t1: online
              ? {
                  online: true,
                  upgrade_available: "20261201",
                  slots: [
                    { resource: "tuner0", channel: "6.1", in_use: true, signal_strength: 92, signal_quality: 100 },
                    { resource: "tuner1", channel: "", in_use: false },
                  ],
                }
              : { online: false, offline_since: now - 1200, last_seen_at: now - 1500, slots: [] },
          },
        }),
      }),
    );
    await page.route("**/api/admin/live-ota/tuners/t1/check", (route) => {
      checked += 1;
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true, online: false, error: "The tuner didn't answer." }) });
    });
    await page.goto("/admin/live-channels?tab=antenna");
    const card = page.getByTestId("admin-antenna-tuner-card");
    await expect(page.getByTestId("admin-antenna-slot")).toHaveCount(1, { timeout: 15_000 });
    await expect(page.getByTestId("admin-antenna-slot")).toContainText("Signal on 6.1");
    await expect(page.getByTestId("admin-antenna-slot")).toContainText("92% · quality 100%");
    await expect(card).toContainText("Update 20261201");

    online = false;
    await card.getByRole("button", { name: "More" }).click();
    await page.getByRole("menuitem", { name: "Check now" }).click();
    await expect.poll(() => checked).toBe(1);
    await expect(page.getByTestId("admin-antenna-offline")).toContainText("Not answering since");
    await expect(card).toContainText("Offline");
  });

  test("Streams panel: who's watching, Full motion, stop; logos in the lineup", async ({ page }) => {
    await mockAntenna(page);
    let profile = "balanced";
    const stopped: string[] = [];
    const patched: unknown[] = [];
    await page.route("**/api/admin/live-ota/streams", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          streams: [
            {
              id: "s1",
              channel_id: "ota:1",
              tuner_id: "t1",
              guide_number: "6.1",
              display_number: "6.1",
              channel_name: "KAAA",
              tuner_name: "HDHomeRun",
              uptime_s: 3900,
              qualities: ["high", "medium"],
              viewers: [
                { name: "Sam", quality: "high", remote: false },
                { name: "Alex", quality: "medium", remote: true },
              ],
              mbps_in: 14.2,
              failovers: 1,
              log_tail: ["[hls] fake warning"],
            },
          ],
          encoders: 2,
          max_encoders: 2,
          profile,
          psip_sweep: { enabled: true },
        }),
      }),
    );
    await page.route("**/api/admin/live-ota/streams/s1", (route) => {
      stopped.push(route.request().method());
      return route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });
    await page.route("**/api/admin/live-ota/settings", (route) => {
      if (route.request().method() === "PATCH") {
        patched.push(route.request().postDataJSON());
        profile = "full_motion";
      }
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ live_ota: { profile } }) });
    });
    await page.goto("/admin/live-channels?tab=antenna");
    const panel = page.getByTestId("admin-antenna-streams");
    await expect(page.getByTestId("admin-antenna-stream")).toHaveCount(1, { timeout: 15_000 });
    await expect(panel).toContainText("2 of 2 encoders in use");
    await expect(panel).toContainText("Sam (High), Alex away (Medium)");
    await expect(panel).toContainText("High + Medium");
    await expect(panel).toContainText("1 h 05 min");
    await expect(panel).toContainText("14.2 Mb/s");
    await expect(panel).toContainText("Moved 1×");
    await panel.getByRole("button", { name: "Log" }).click();
    await expect(page.getByTestId("admin-antenna-stream-log")).toContainText("fake warning");

    await page.getByTestId("admin-antenna-profile-full_motion").click();
    await expect.poll(() => patched).toEqual([{ profile: "full_motion" }]);
    await expect(page.getByTestId("admin-antenna-profile-full_motion")).toHaveAttribute("aria-pressed", "true");

    await page.getByTestId("admin-antenna-stream-stop").click();
    await page.getByRole("button", { name: "Stop stream" }).click();
    await expect.poll(() => stopped).toEqual(["DELETE"]);

    // Lineup: an initials tile where there's no logo; its editor offers upload and a link.
    const logo = page.getByTestId("admin-antenna-logo").first();
    await expect(logo).toHaveText("KA");
    await logo.click();
    await expect(page.getByRole("dialog", { name: "Logo for 6.1" })).toContainText("Upload an image");
  });

  test("no tuner yet: Find a tuner, then adopt", async ({ page }) => {
    await mockAntenna(page, { tuners: false });
    let adopted: unknown = null;
    await page.route("**/api/admin/live-ota/tuners", async (route) => {
      if (route.request().method() === "POST") {
        adopted = JSON.parse(route.request().postData() || "{}");
        return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ tuner: { id: "t1", name: "HDHomeRun" } }) });
      }
      return route.fallback();
    });
    await page.goto("/admin/live-channels?tab=antenna");
    const find = page.getByTestId("admin-antenna-find");
    await expect(find).toBeVisible({ timeout: 15_000 });
    await expect(find).toContainText("HDHomeRun · HDHR5-2US");
    await expect(find).toContainText("SiliconDust lookup is off");
    if (process.env.ANTENNA_SHOTS) {
      await page.waitForTimeout(1500);
      await page.screenshot({ path: `${process.env.ANTENNA_SHOTS}/find.png` });
    }
    await page.getByTestId("admin-antenna-adopt").click();
    await expect.poll(() => adopted).toEqual({ address: "192.0.2.40" });
  });

  test("Find a tuner: connect a Tvheadend server with a login", async ({ page }) => {
    await mockAntenna(page, { tuners: false });
    let adopted: Record<string, unknown> | null = null;
    await page.route("**/api/admin/live-ota/tuners", async (route) => {
      if (route.request().method() === "POST") {
        adopted = JSON.parse(route.request().postData() || "{}");
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ tuner: { id: "t2", name: "Tvheadend", driver: "tvheadend", has_secret: true } }),
        });
      }
      return route.fallback();
    });
    await page.goto("/admin/live-channels?tab=antenna");
    const card = page.getByTestId("admin-antenna-tvheadend");
    await expect(card).toBeVisible({ timeout: 15_000 });
    await card.getByLabel("Server address").fill("192.0.2.60:9981");
    await card.getByLabel("User name").fill("viewer");
    await card.getByLabel("Password").fill("not-a-real-password");
    await page.getByTestId("admin-antenna-tvheadend-add").click();
    await expect.poll(() => adopted).toEqual({
      driver: "tvheadend",
      address: "192.0.2.60:9981",
      username: "viewer",
      password: "not-a-real-password",
    });
  });

  test("Antenna off: no tabs, and the switch turns it on", async ({ page }) => {
    let saved: Record<string, unknown> | null = null;
    await page.route("**/api/settings", async (route: Route) => {
      if (route.request().method() !== "PUT") return route.continue();
      saved = route.request().postDataJSON();
      const body = { ...(saved as Record<string, unknown>) };
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto("/admin/live-channels");
    await expect(page.getByTestId("admin-live-tab-antenna")).toHaveCount(0);
    const toggle = page.getByTestId("admin-antenna-switch-input");
    const copyBox = await page.getByTestId("admin-antenna-switch").locator(".lls-row-copy").boundingBox();
    expect(copyBox?.width ?? 0).toBeGreaterThan(200);
    await expect(toggle).not.toBeChecked();
    await page.getByTestId("admin-antenna-switch").locator("label.settings-switch").click();
    await expect.poll(() => (saved?.features as Record<string, unknown> | undefined)?.live_ota_enabled).toBe(true);
    await expect(page.getByTestId("admin-live-tab-antenna")).toBeVisible();
  });
});
