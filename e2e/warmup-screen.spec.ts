import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

/**
 * The warm-up while playback starts (design/specs/warmup.md): a start that stays
 * quiet shows the board's stage (scaled 1920×1080), the title block, a line, the
 * honest status and the cancel hint; phones get the page layout.
 */
async function quietStart(page: Page) {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, {});
  await page.route("**/api/library/playback/start", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        session_id: "s-warm",
        title: "[Title]",
        year: 1995,
        duration_ms: 170 * 60_000,
        poster_url: "",
        backdrop_url: "",
        master_url: "/api/library/playback/s-warm/never.m3u8",
        view_offset_ms: 0,
        step: "encoding_audio",
        reason: "MP4 container; H.264 playable on web",
        state: "preparing",
      }),
    });
  });
  // The stream never answers, so the picture never comes and the warm-up holds.
  await page.route("**/api/library/playback/s-warm/**", () => new Promise(() => {}));
  await page.route("**/api/playback/warmup-lines**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ version: 1, general: ["switching VHS tapes."], steps: {} }),
    }),
  );
}

test.describe("Warm-up screen (mocked)", () => {
  test("a quiet start shows the board's stage, scaled to fit", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await quietStart(page);
    await page.goto("/watch/1");
    const screen = page.getByTestId("warmup-screen");
    await expect(screen).toBeVisible({ timeout: 15_000 });
    await expect(screen).toHaveAttribute("data-layout", "stage");
    await expect(screen.locator(".warmup-stage")).toHaveAttribute("data-scale", "0.7500");
    await expect(screen.locator(".warmup-kicker")).toHaveText(/Now starting · On this screen/i);
    await expect(screen.locator(".warmup-meta")).toHaveText("1995 · 2h 50m");
    await expect(page.getByTestId("warmup-status")).toContainText("Preparing the sound for your speakers");
    await expect(page.getByTestId("warmup-back")).toHaveText("Press Esc to cancel");
  });

  test("a slow start says so, not how the file is packed", async ({ page }) => {
    await page.clock.install();
    await quietStart(page);
    await page.goto("/watch/1");
    await expect(page.getByTestId("library-player")).toBeVisible();
    await page.clock.runFor(60_000);
    const choices = page.getByTestId("warmup-choices");
    await expect(choices).toContainText("This is taking longer than it should.");
    await expect(choices).not.toContainText("container");
    await expect(choices.getByRole("button", { name: "Keep waiting" })).toBeVisible();
  });

  test("phones get the page layout", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await quietStart(page);
    await page.goto("/watch/1");
    const screen = page.getByTestId("warmup-screen");
    await expect(screen).toBeVisible({ timeout: 15_000 });
    await expect(screen).toHaveAttribute("data-layout", "page");
    await expect(screen.locator(".warmup-title")).toHaveCSS("font-size", "34px");
  });
});
