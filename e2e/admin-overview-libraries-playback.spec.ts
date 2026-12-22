import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Overview, Libraries & Playback board layouts", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("Overview shows 4-stat strip, Needs you, Keep it safe, Library pulse, and At a glance", async ({
    page,
  }) => {
    const now = Date.now() / 1000;
    await page.route("**/api/admin/health/summary", (route) =>
      route.fulfill({
        json: {
          server: { version: "1.50.0", uptime_s: 259200, status: "healthy", errors_24h: 0 },
          playing: { total: 2, engine: 1, plex: 1 },
          disk: { path: "/config", used_percent: 71, free_bytes: 50_000_000_000, total_bytes: 200_000_000_000 },
          backup: { latest_at: now - 1800, size_bytes: 214_000_000, kept: 14 },
          arrivals: {
            last_seen_at: now - 120,
            last_source: "plex-events",
            poll_interval_minutes: 15,
            status: "healthy",
            stale: false,
            sources: {},
          },
          problems: [],
          generated_at: now,
        },
      }),
    );

    await page.goto("/admin/overview");
    await expect(page.getByTestId("admin-overview-page")).toBeVisible();
    await expect(page.getByTestId("admin-overview-stats")).toBeVisible();
    await expect(page.getByTestId("overview-stat-playing")).toContainText("2");
    await expect(page.getByTestId("owner-needs-attention")).toBeVisible();
    await expect(page.getByTestId("admin-overview-keep-safe")).toBeVisible();
    await expect(page.getByTestId("admin-backup-snapshot")).toContainText("214 MB · 14 kept");
    await expect(page.getByTestId("my-taste-export-button")).toBeVisible();
    await expect(page.getByTestId("admin-library-pulse")).toBeVisible();
    await expect(page.getByTestId("overview-arrivals-row")).toContainText("Healthy");
    await expect(page.getByTestId("overview-server-row")).toContainText("1.50.0 · up 3 days · disk 71%");

    // Backup button stays disabled until vault checkbox is checked.
    await expect(page.getByTestId("admin-backup-snapshot-button")).toBeDisabled();
    await page.getByTestId("admin-backup-snapshot-ack").click();
    await expect(page.getByTestId("admin-backup-snapshot-button")).toBeEnabled();
  });

  test("Libraries renders Plex table, 2x2 action cards, and working tab jumps", async ({ page }) => {
    await page.goto("/admin/libraries");
    await expect(page.getByTestId("libraries-hub")).toBeVisible();
    await expect(page.getByTestId("libraries-header-sync-button")).toBeVisible();
    await expect(page.getByTestId("libraries-plex-table-card")).toBeVisible();
    await expect(page.getByTestId("libraries-board-cards")).toBeVisible();
    await expect(page.getByTestId("arrivals-card")).toBeVisible();

    await page.getByTestId("libraries-card-identify").click();
    await expect(page.getByTestId("libraries-panel-rematch")).toHaveClass(/is-active-panel/);

    await page.getByTestId("libraries-hub-tab-sync").click();
    await page.getByTestId("libraries-card-investigate").click();
    await expect(page.getByTestId("libraries-panel-repair")).toHaveClass(/is-active-panel/);
  });

  test("Playback switches Off / Just me / Everyone via segmented control", async ({ page }) => {
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true, play_through_projectionist: false });
    await page.route("**/api/features", (route) =>
      route.fulfill({
        json: {
          features: {
            multi_user_enabled: true,
            play_through_projectionist: false,
            play_through_just_for_me: false,
            llm_configured: true,
          },
          addresses: { away: "https://watch.example" },
          auth_methods: ["plex"],
          auth: { mode: "plex", plex_login_enabled: true },
        },
      }),
    );
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });

    let engineSettingValue: boolean | null = null;
    let justForMeValue: boolean | null = null;
    await page.route("**/api/playback/engine-setting", async (route) => {
      const body = route.request().postDataJSON() as { play_through_projectionist?: boolean };
      engineSettingValue = Boolean(body?.play_through_projectionist);
      await route.fulfill({ json: { play_through_projectionist: engineSettingValue } });
    });
    await page.route("**/api/auth/me", async (route) => {
      if (route.request().method() === "PATCH") {
        const body = route.request().postDataJSON() as { play_through_just_for_me?: boolean };
        justForMeValue = Boolean(body?.play_through_just_for_me);
        await route.fulfill({ json: { play_through_just_for_me: justForMeValue } });
        return;
      }
      await route.continue();
    });
    await page.route("**/api/playback/playability**", (route) =>
      route.fulfill({ json: { running: false, profiles: [], message: "No playability report yet." } }),
    );
    await page.route("**/api/playback/copies**", (route) =>
      route.fulfill({ json: { overnight: false, budget_bytes: 200 * 1024 * 1024 * 1024, used_bytes: 0, queue: [] } }),
    );
    await page.route("**/api/playback/quality-ceiling", (route) =>
      route.fulfill({ json: { quality_ceiling: "1080p" } }),
    );

    await page.goto("/admin/playback");
    await expect(page.getByTestId("play-through-mode")).toBeVisible();
    await expect(page.getByTestId("play-through-off")).toHaveAttribute("aria-checked", "true");

    await page.getByTestId("play-through-just-for-me").click();
    await expect(page.getByTestId("play-through-just-for-me")).toHaveAttribute("aria-checked", "true");
    expect(justForMeValue).toBe(true);

    await page.getByTestId("play-through-projectionist").click();
    await expect(page.getByTestId("play-through-projectionist")).toHaveAttribute("aria-checked", "true");
    expect(engineSettingValue).toBe(true);

    // Narrow mobile layout stays on-canvas without horizontal overflow.
    await page.setViewportSize({ width: 390, height: 844 });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });
});
