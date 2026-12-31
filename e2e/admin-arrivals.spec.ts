import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Libraries → Arrivals card (design/boards/new-episodes/admin-arrivals.html):
// per-source rows, poll interval selector, toggles persisted via PUT /api/settings,
// and webhook How-to hint.

test.describe("Admin → Libraries → Arrivals card", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("renders all arrival sources, updates poll interval and toggles, and expands webhook How to", async ({
    page,
  }) => {
    const now = Date.now() / 1000;
    await page.route("**/api/admin/health/summary", (route) =>
      route.fulfill({
        json: {
          server: { version: "9.9.9", uptime_s: 7200, status: "healthy", errors_24h: 0 },
          playing: { total: 0, engine: 0, plex: 0 },
          disk: null,
          backup: null,
          arrivals: {
            last_seen_at: now - 120,
            last_source: "plex-events",
            poll_interval_minutes: 15,
            status: "healthy",
            stale: false,
            sources: {
              "plex-poll": { last_at: now - 720, count_24h: 3, enabled: true, configured: true },
              "plex-events": { last_at: now - 120, count_24h: 5, enabled: true, configured: true },
              "plex-webhook": { last_at: null, count_24h: 0, configured: false },
              "arr-imports": { last_at: now - 840, count_24h: 2, enabled: true, configured: true },
            },
          },
          problems: [],
          generated_at: now,
        },
      }),
    );

    const savedPatches: Record<string, unknown>[] = [];
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as Record<string, unknown>;
        savedPatches.push(body);
        await route.continue();
        return;
      }
      await route.continue();
    });

    await page.goto("/admin/library/arrivals");
    const card = page.getByTestId("arrivals-card");
    await expect(card).toBeVisible();
    await expect(page.getByTestId("arrivals-source-plex-poll")).toContainText("Plex · polling");
    await expect(page.getByTestId("arrivals-source-plex-poll")).toContainText("last 12 min ago");
    await expect(page.getByTestId("arrivals-source-plex-poll")).toContainText("3 new");
    await expect(page.getByTestId("arrivals-source-plex-events")).toContainText("last event 2 min ago");
    await expect(page.getByTestId("arrivals-source-plex-webhook")).toContainText("Needs Plex Pass");
    await expect(page.getByTestId("arrivals-source-arr-imports")).toContainText("last 14 min ago");

    // Health row shows latest arrival source and Healthy status.
    await expect(page.getByTestId("arrivals-health-row")).toContainText(
      "Arrivals: last seen 2 min ago via the event stream",
    );
    await expect(page.getByTestId("arrivals-health-row")).toContainText("Healthy");

    // Webhook How-to reveals the tokenized endpoint path.
    await expect(page.getByTestId("arrivals-webhook-howto")).toHaveCount(0);
    await page.getByTestId("arrivals-webhook-howto-btn").click();
    await expect(page.getByTestId("arrivals-webhook-howto")).toContainText(
      "/api/webhooks/plex/<secret>",
    );

    // Change poll interval and toggle event stream + new episode cards.
    await page.getByTestId("arrivals-poll-interval").selectOption("30");
    await expect.poll(() => savedPatches.some((p) => p.arrivals_poll_minutes === 30)).toBeTruthy();

    await page.getByTestId("arrivals-toggle-events").click();
    await expect.poll(() => savedPatches.some((p) => p.arrivals_event_stream === false)).toBeTruthy();

    await page.getByTestId("arrivals-toggle-cards").click();
    await expect
      .poll(() => savedPatches.some((p) => p.arrivals_new_episode_cards === false))
      .toBeTruthy();
  });

  test("registers and disconnects Plex webhook automatically with one click", async ({ page }) => {
    const now = Date.now() / 1000;
    let webhookRegistered = false;
    let registeredOrigin = "";
    const registerPayloads: Record<string, unknown>[] = [];

    await page.route("**/api/admin/health/summary", (route) =>
      route.fulfill({
        json: {
          server: { version: "9.9.9", uptime_s: 7200, status: "healthy", errors_24h: 0 },
          playing: { total: 0, engine: 0, plex: 0 },
          disk: null,
          backup: null,
          arrivals: {
            last_seen_at: now - 120,
            last_source: "plex-events",
            poll_interval_minutes: 15,
            status: "healthy",
            stale: false,
            sources: {
              "plex-poll": { last_at: now - 720, count_24h: 3, enabled: true, configured: true },
              "plex-events": { last_at: now - 120, count_24h: 5, enabled: true, configured: true },
              "plex-webhook": {
                last_at: null,
                count_24h: 0,
                configured: webhookRegistered,
                registered: webhookRegistered,
                registered_origin: registeredOrigin,
              },
              "arr-imports": { last_at: now - 840, count_24h: 2, enabled: true, configured: true },
            },
          },
          problems: [],
          generated_at: now,
        },
      }),
    );

    await page.route("**/api/admin/plex-webhook/status", (route) =>
      route.fulfill({
        json: {
          plex_connected: true,
          plex_pass_webhooks: true,
          registered: webhookRegistered,
          registered_origin: registeredOrigin,
          suggested_base_url: "http://192.0.2.10:8788",
          has_secret: webhookRegistered,
          last_seen_at: null,
          registered_at: webhookRegistered ? now : null,
        },
      }),
    );

    await page.route("**/api/admin/plex-webhook/register", async (route) => {
      const body = (route.request().postDataJSON() || {}) as Record<string, unknown>;
      registerPayloads.push(body);
      webhookRegistered = true;
      registeredOrigin = String(body.base_url || "http://192.0.2.10:8788");
      await route.fulfill({
        json: {
          plex_connected: true,
          plex_pass_webhooks: true,
          registered: true,
          registered_origin: registeredOrigin,
          suggested_base_url: registeredOrigin,
          has_secret: true,
          last_seen_at: null,
          registered_at: now,
        },
      });
    });

    await page.route("**/api/admin/plex-webhook", async (route) => {
      if (route.request().method() === "DELETE") {
        webhookRegistered = false;
        registeredOrigin = "";
        await route.fulfill({
          json: {
            plex_connected: true,
            plex_pass_webhooks: true,
            registered: false,
            registered_origin: "",
            suggested_base_url: "http://192.0.2.10:8788",
            has_secret: true,
            last_seen_at: null,
            registered_at: null,
          },
        });
        return;
      }
      await route.continue();
    });

    await page.goto("/admin/library/arrivals");
    const setupPanel = page.getByTestId("arrivals-webhook-setup-panel");
    await expect(setupPanel).toBeVisible();
    await expect(page.getByTestId("arrivals-webhook-base-url")).toHaveValue(
      "http://192.0.2.10:8788",
    );

    await page.getByTestId("arrivals-webhook-register-btn").click();
    await expect(page.getByTestId("arrivals-source-plex-webhook")).toContainText("Registered");
    await expect(page.getByTestId("arrivals-webhook-register-btn")).toHaveText("Re-register");
    await expect(page.getByTestId("arrivals-webhook-disconnect-btn")).toBeVisible();
    expect(registerPayloads[0]).toEqual({ base_url: "http://192.0.2.10:8788" });

    await page.getByTestId("arrivals-webhook-disconnect-btn").click();
    await expect(page.getByTestId("arrivals-source-plex-webhook")).toContainText("Not set up");
    await expect(page.getByTestId("arrivals-webhook-disconnect-btn")).toHaveCount(0);
  });

  test("shows calm Plex Pass note and hides auto-setup when Plex Pass is inactive", async ({
    page,
  }) => {
    const now = Date.now() / 1000;
    await page.route("**/api/admin/health/summary", (route) =>
      route.fulfill({
        json: {
          server: { version: "9.9.9", uptime_s: 7200, status: "healthy", errors_24h: 0 },
          playing: { total: 0, engine: 0, plex: 0 },
          disk: null,
          backup: null,
          arrivals: {
            last_seen_at: now - 120,
            last_source: "plex-events",
            poll_interval_minutes: 15,
            status: "healthy",
            stale: false,
            sources: {
              "plex-poll": { last_at: now - 720, count_24h: 3, enabled: true, configured: true },
              "plex-events": { last_at: now - 120, count_24h: 5, enabled: true, configured: true },
              "plex-webhook": { last_at: null, count_24h: 0, configured: false },
              "arr-imports": { last_at: now - 840, count_24h: 2, enabled: true, configured: true },
            },
          },
          problems: [],
          generated_at: now,
        },
      }),
    );

    await page.route("**/api/admin/plex-webhook/status", (route) =>
      route.fulfill({
        json: {
          plex_connected: true,
          plex_pass_webhooks: false,
          registered: false,
          registered_origin: "",
          suggested_base_url: "http://192.0.2.10:8788",
          has_secret: false,
          last_seen_at: null,
          registered_at: null,
        },
      }),
    );

    await page.goto("/admin/library/arrivals");
    const row = page.getByTestId("arrivals-source-plex-webhook");
    await expect(row).toContainText("Requires Plex Pass");
    await expect(row).toContainText(
      "Needs Plex Pass — Plex event stream and polling already track arrivals",
    );
    await expect(page.getByTestId("arrivals-webhook-setup-panel")).toHaveCount(0);
  });
});
