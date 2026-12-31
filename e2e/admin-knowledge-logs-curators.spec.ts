import { test, expect } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Library knowledge, Logs, and Curators (board rebuild)", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("Library knowledge renders moods/tags, scrubber toggle, and Waiting for review card", async ({ page }) => {
    let trickplayEnabled = true;
    await page.route("**/api/admin/knowledge-ops/summary", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          pending_facet_candidates: 1,
          pending_all_augmentations: 1,
          signals_7d: 4,
          signals_30d: 12,
          approve_rate_30d: 0.75,
          reject_rate_30d: 0.25,
          funnel: { observed: 10, at_threshold: 4, staged_pending: 1, staged_approved: 3, staged_rejected: 1 },
          trickplay: { enabled: trickplayEnabled, covered_titles: 42, total_titles: 100, total_bytes: 1048576, queued_count: 2 },
        }),
      });
    });
    await page.route("**/api/admin/knowledge-ops/trickplay", async (route) => {
      const payload = route.request().postDataJSON();
      trickplayEnabled = Boolean(payload?.enabled);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ enabled: trickplayEnabled, covered_titles: 42, total_titles: 100, total_bytes: 1048576, queued_count: 2 }),
      });
    });

    await page.goto("/admin/taxonomy");
    await expect(page.getByRole("heading", { name: "Collections & knowledge" })).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("knowledge-moods-card")).toBeVisible();
    await expect(page.getByTestId("knowledge-waiting-card")).toBeVisible();
    await expect(page.getByTestId("knowledge-ops-trickplay-coverage")).toContainText("42 of 100 titles");

    await page.getByText("Generate scrubber thumbnails while idle").click();
    await expect(page.getByTestId("taxonomy-feedback")).toContainText("Scrubber thumbnail generation turned off");
  });

  test("Logs page renders filter bar with quick severity pills and monospace rows", async ({ page }) => {
    await page.route("**/api/admin/logs?*", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          exists: true,
          path: "/config/logs/projectionist.log",
          next_offset: 120,
          loggers: ["projectionist.live", "projectionist.playback"],
          lines: [
            { id: 1, timestamp: "2026-12-08 10:00:01", level: "INFO", logger: "projectionist.live", message: "Channel 1 rebuilt", raw: "INFO Channel 1 rebuilt" },
            { id: 2, timestamp: "2026-12-08 10:01:02", level: "WARNING", logger: "projectionist.playback", message: "Remux restarted after seek", raw: "WARNING Remux restarted after seek" },
          ],
        }),
      });
    });

    await page.goto("/admin/logs");
    await expect(page.getByRole("heading", { name: "Logs" })).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("logs-card")).toBeVisible();
    await expect(page.getByTestId("logs-download")).toBeVisible();
    await expect(page.getByTestId("logs-line").first()).toBeVisible();

    await page.getByTestId("logs-quick-level-warnings").click();
    await expect(page.getByTestId("logs-level-filter")).toHaveValue("WARNING");
  });

  test("Curators page renders preset cards, editor, and live Sample note without mobile overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/admin/persona");
    await expect(page.getByRole("heading", { name: "Curators" })).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("curator-editor-card")).toBeVisible();
    await expect(page.getByTestId("curator-sample-card")).toBeVisible();
    await page.getByTestId("curator-try-another").click();
    await expect(page.getByTestId("curator-sample-quote")).toBeVisible();

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(4);
  });
});
