import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Connections: one card per service with a status pill.
// Manage opens the key form in a sheet.

test.describe("Admin → Connections", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("service cards each with a pill", async ({ page }) => {
    await page.goto("/admin/connections");
    await expect(page.getByTestId("system-connections-status")).toBeVisible();
    const cards = page.getByTestId("connections-overview").locator(".connection-card");
    await expect(cards).toHaveCount(10);
    await expect(cards.locator("b")).toHaveText([
      "Plex",
      "Radarr",
      "Sonarr",
      "TMDB",
      "OpenSubtitles",
      "Fanart.tv",
      "Tautulli",
      "Mail",
      "Language model",
      "Push (Apprise)",
    ]);
    for (const id of [
      "plex",
      "radarr",
      "sonarr",
      "tmdb",
      "opensubtitles",
      "fanart",
      "tautulli",
      "mail",
      "llm",
      "apprise",
    ]) {
      await expect(page.getByTestId(`connection-status-${id}`)).toBeVisible();
    }
    await expect(page.getByText("Keys are stored encrypted and never shown again.").first()).toBeVisible();

    const logos = page.getByTestId("connections-overview").locator(".connection-card-logo");
    await expect(logos).toHaveCount(10);
    await expect(logos.locator("svg")).toHaveCount(10);
    const logoTexts = await logos.allInnerTexts();
    expect(logoTexts.map((t) => t.trim())).toEqual(["", "", "", "", "", "", "", "", "", ""]);
    const headsText = (
      await page.getByTestId("connections-overview").locator(".connection-card-head").allInnerTexts()
    ).join(" ");
    for (const rawLigature of ["play_circle", "movie", "subtitles", "auto_awesome", "notifications"]) {
      expect(headsText).not.toContain(rawLigature);
    }
  });

  test("Manage opens the form and Mail goes to Letters", async ({ page }) => {
    await page.goto("/admin/connections");
    await page.getByTestId("connection-card-llm").getByRole("button", { name: "Manage" }).click();
    await expect(page.getByTestId("connection-sheet")).toBeVisible();
    await expect(page.getByTestId("connections-llm-fields")).toBeVisible();
    await page.getByTestId("connection-sheet-close").click();
    await page.getByTestId("connection-card-mail").getByRole("link").first().click();
    await expect(page).toHaveURL(/\/admin\/letters\/email$/);
  });
});
