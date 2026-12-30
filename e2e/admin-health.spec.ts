import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Health (design/boards/settings-admin/admin-health): four stat cards
// (Server, Playing now, Disk, Last backup) and Recent problems with Open logs,
// above the existing Sync / Usage / Issues / Security tabs.

test.describe("Admin → Health", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("the four cards come from the server", async ({ page }) => {
    await page.goto("/admin/health");
    await expect(page.getByRole("heading", { level: 1, name: "Health" })).toBeVisible();
    await expect(page.getByTestId("health-cards").locator(".health-card")).toHaveCount(4);
    await expect(page.getByTestId("health-card-server").locator(".health-card-value")).toHaveText(/^\d+\.\d+\.\d+/);
    await expect(page.getByTestId("health-card-playing").locator(".health-card-value")).toHaveText("0");
    await expect(page.getByTestId("health-problems")).toBeVisible();
    await expect(page.getByTestId("health-tabs")).toBeVisible();
  });

  test("problems read newest first with their level, and Open logs goes to Logs", async ({ page }) => {
    const now = Date.now() / 1000;
    await page.route("**/api/admin/health/summary", (route) =>
      route.fulfill({
        json: {
          server: { version: "9.9.9", uptime_s: 3 * 86400, status: "attention", errors_24h: 1 },
          playing: { total: 2, engine: 1, plex: 1 },
          disk: { path: "/data", used_percent: 71, free_bytes: 1.9e12, total_bytes: 6.5e12 },
          backup: { latest_at: now - 3600, size_bytes: 214e6, kept: 14 },
          problems: [
            { at: now - 60, level: "ERROR", logger: "watch_history", message: "Plex at [server] timed out" },
            { at: now - 600, level: "WARNING", logger: "subtitles", message: "pausing after 429" },
          ],
          generated_at: now,
        },
      }),
    );
    await page.goto("/admin/health");
    const server = page.getByTestId("health-card-server");
    await expect(server).toContainText("9.9.9");
    await expect(server).toContainText("Needs a look");
    await expect(server).toContainText("up 3 days");
    await expect(page.getByTestId("health-card-playing")).toContainText("1 through Projectionist · 1 on Plex");
    await expect(page.getByTestId("health-card-disk")).toContainText("71 %");
    await expect(page.getByTestId("health-card-disk")).toContainText("1.9 TB free on /data");
    await expect(page.getByTestId("health-card-backup")).toContainText("214 MB · 14 kept");
    const lines = page.getByTestId("health-problem-lines").locator(".health-log-line");
    await expect(lines).toHaveCount(2);
    await expect(lines.nth(0)).toContainText("Error");
    await expect(lines.nth(0)).toContainText("Plex at [server] timed out");
    await expect(lines.nth(1)).toContainText("Warning");
    await expect(lines.nth(1)).toContainText("pausing after 429");
    await page.getByTestId("health-open-logs").click();
    await expect(page).toHaveURL(/\/admin\/system\/logs$/);
  });

  test("arrivals line shows last seen time, source, and quiet warning when stale", async ({ page }) => {
    const now = Date.now() / 1000;
    await page.route("**/api/admin/health/summary", (route) =>
      route.fulfill({
        json: {
          server: { version: "9.9.9", uptime_s: 3 * 86400, status: "healthy", errors_24h: 0 },
          playing: { total: 0, engine: 0, plex: 0 },
          disk: { path: "/data", used_percent: 42, free_bytes: 2.5e12, total_bytes: 4.0e12 },
          backup: { latest_at: now - 3600, size_bytes: 214e6, kept: 7 },
          arrivals: {
            last_seen_at: now - 45 * 60,
            last_source: "plex-events",
            poll_interval_minutes: 15,
            status: "warn",
            stale: true,
            sources: {},
          },
          problems: [],
          generated_at: now,
        },
      }),
    );
    await page.goto("/admin/health");
    const line = page.getByTestId("health-arrivals-line");
    await expect(line).toBeVisible();
    await expect(line).toContainText("Arrivals: last seen 45 min ago via the event stream");
    await expect(page.getByTestId("health-arrivals-warn")).toContainText("Quiet");
  });
});
