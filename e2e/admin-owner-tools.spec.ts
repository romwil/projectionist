/**
 * Owner tools the server already has (ui-gaps A8–A14).
 */
import { expect, test } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockSetupStatus,
  resetMockCertifications,
} from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin owner tools", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true, plex_collections_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
  });

  test("Playability checks a title and shows the plan in plain words", async ({ page }) => {
    await page.route("**/api/library/query**", (route) =>
      route.fulfill({
        json: {
          total_matched: 1,
          returned: 1,
          offset: 0,
          has_more: false,
          items: [
            {
              id: 1,
              rating_key: "rk-night-ferry",
              title: "Night Ferry",
              year: 1998,
              media_type: "movie",
              in_library: true,
            },
          ],
        },
      }),
    );
    await page.route("**/api/playback/plan**", (route) =>
      route.fulfill({
        json: {
          rating_key: "rk-night-ferry",
          plan: "audio",
          profile: "chrome",
          reason: "H.264 video is playable on chrome; DTS audio is not, so the audio is transcoded",
        },
      }),
    );
    await page.goto("/admin/watching/playability");
    await expect(page.getByTestId("playability-check-title")).toBeVisible();
    await page.getByTestId("playability-check-query").fill("Night Ferry");
    await page.getByTestId("playability-check-search").click();
    await page.getByTestId("playability-check-hit-rk-night-ferry").click();
    await expect(page.getByTestId("playability-check-headline")).toContainText(
      "The picture stays; the sound is converted.",
    );
    await expect(page.getByTestId("playability-check-plan")).not.toContainText("/data/");
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("Health shows server speed and the watch ledger, and repair asks first", async ({ page }) => {
    await page.route("**/api/admin/runtime", (route) =>
      route.fulfill({
        json: {
          uptime_s: 12,
          latency: {
            api: { window: 8, p50_ms: 40, p95_ms: 70, max_ms: 90 },
            library_query: { window: 4, p50_ms: 500, p95_ms: 700, max_ms: 760 },
            playback: { window: 2, p50_ms: 120, p95_ms: 200, max_ms: 240 },
            live: { window: 0 },
            chat: { window: 1, p50_ms: 900, p95_ms: 900, max_ms: 900 },
            probe: { window: 3, p50_ms: 8, p95_ms: 12, max_ms: 14 },
          },
        },
      }),
    );
    await page.route("**/api/admin/watch-tracker/status", (route) =>
      route.fulfill({
        json: {
          events_total: 4,
          events_mapped: 3,
          events_unmapped: 1,
          sessions: 2,
          completions: 1,
          sources: [{ source: "plex_history", capability: "available" }],
        },
      }),
    );
    let repaired = false;
    await page.route("**/api/admin/watch-tracker/repair-identities", async (route) => {
      repaired = true;
      await route.fulfill({ json: { status: "ok" } });
    });
    await page.goto("/admin/system/health");
    await expect(page.getByTestId("health-server-speed-api")).toContainText("Typical 40 ms");
    await expect(page.getByTestId("health-server-speed-api")).toContainText("slowest 90 ms");
    await expect(page.getByTestId("health-server-speed-tone-api")).toHaveAttribute("data-tone", "ok");
    await expect(page.getByTestId("health-server-speed-tone-library_query")).toHaveAttribute(
      "data-tone",
      "warn",
    );
    await expect(page.getByTestId("health-watch-ledger-lines")).toContainText("4 watch events");
    await expect(page.getByTestId("health-watch-ledger-lines")).not.toContainText("Night Ferry");
    await page.getByTestId("health-watch-ledger-repair").click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "Repair account links" }).last().click();
    await expect.poll(() => repaired).toBe(true);
    await expect(page.getByTestId("health-watch-ledger-note")).toContainText("Account links were refreshed.");
  });

  test("Fix-ups lists still unmatched titles with the existing repair actions", async ({ page }) => {
    await page.route("**/api/admin/rematch/repairs", (route) =>
      route.fulfill({
        json: {
          items: [
            {
              id: 12,
              source: "radarr_register",
              title: "Night Ferry",
              year: 1998,
              kind: "failed",
              message: "Radarr did not take this title.",
              media_type: "movie",
              actions: ["retry", "skip", "rematch"],
            },
          ],
          total: 1,
        },
      }),
    );
    await page.goto("/admin/library/fix-ups");
    await expect(page.getByTestId("libraries-panel-unmatched")).toBeVisible();
    await expect(page.getByTestId("repair-miss-title-12")).toContainText("Night Ferry");
    await expect(page.getByTestId("repair-retry-12")).toBeVisible();
    await expect(page.getByTestId("repair-skip-12")).toBeVisible();
  });

  test("Tasks can rebuild For-you rails and expand last runs", async ({ page }) => {
    let railBusy = false;
    await page.route("**/api/admin/weekly-rail/status", (route) =>
      route.fulfill({ json: { busy: railBusy, message: railBusy ? "Rebuilding rails" : "Ready to rebuild" } }),
    );
    await page.route("**/api/admin/weekly-rail/generate", (route) => {
      railBusy = true;
      return route.fulfill({ json: { busy: true, accepted: true, message: "Rebuilding rails" } });
    });
    await page.route("**/api/admin/scheduled-tasks-log**", (route) =>
      route.fulfill({
        json: {
          events: [
            { seq: 1, ts: 1_700_000_000, task: "household_backup", level: "status", message: "Finished backup" },
          ],
          latest_seq: 1,
        },
      }),
    );
    await page.goto("/admin/system/tasks");
    await expect(page.getByTestId("tasks-weekly-rail")).toBeVisible();
    await page.getByTestId("tasks-weekly-rail-generate").click();
    await expect(page.getByTestId("tasks-weekly-rail-busy")).toBeVisible();
    await page.getByTestId("tasks-view-all").click();
    const toggle = page.locator("[data-testid^='task-last-runs-toggle-']").first();
    await expect(toggle).toBeVisible();
    await toggle.click();
  });

  test("Plex page explains curator collections and opens Chat when the switch is on", async ({ page }) => {
    await page.goto("/admin/library/plex");
    await expect(page.getByTestId("plex-collections-chat")).toBeVisible();
    await page.getByTestId("plex-collections-open-chat").click();
    await expect(page).toHaveURL(/\/chat/);
  });
});
