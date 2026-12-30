import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Connections (design/boards/settings-admin/admin-connections): one
// card per service with a status pill, a few facts and its actions, above the
// forms where keys are entered.

test.describe("Admin → Connections", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("six service cards in the board's order, each with a pill", async ({
    page,
  }) => {
    await page.goto("/admin/connections");
    const cards = page
      .getByTestId("connections-overview")
      .locator(".connection-card");
    await expect(cards).toHaveCount(6);
    await expect(cards.locator("b")).toHaveText([
      "Plex",
      "TMDB",
      "OpenSubtitles",
      "Mail",
      "Language model",
      "Push (Apprise)",
    ]);
    for (const id of [
      "plex",
      "tmdb",
      "opensubtitles",
      "mail",
      "llm",
      "apprise",
    ]) {
      await expect(page.getByTestId(`connection-status-${id}`)).toBeVisible();
    }
    await expect(
      page.getByText("Keys are stored encrypted and never shown again."),
    ).toBeVisible();

    // Every service card renders an inline SVG icon (never raw Material Symbols ligature text).
    const logos = page.getByTestId("connections-overview").locator(".connection-card-logo");
    await expect(logos).toHaveCount(6);
    await expect(logos.locator("svg")).toHaveCount(6);
    const logoTexts = await logos.allInnerTexts();
    expect(logoTexts.map((t) => t.trim())).toEqual(["", "", "", "", "", ""]);
    const headsText = (await page.getByTestId("connections-overview").locator(".connection-card-head").allInnerTexts()).join(" ");
    for (const rawLigature of [
      "play_circle",
      "movie",
      "subtitles",
      "auto_awesome",
      "notifications",
    ]) {
      expect(headsText).not.toContain(rawLigature);
    }
  });

  test("Manage scrolls to the form and Mail goes to Admin → Mail", async ({
    page,
  }) => {
    await page.goto("/admin/connections");
    await page
      .getByTestId("connection-card-llm")
      .getByRole("button", { name: "Manage" })
      .click();
    await expect(page.locator("#connections-llm")).toBeInViewport();
    await page
      .getByTestId("connection-card-mail")
      .getByRole("link")
      .first()
      .click();
    await expect(page).toHaveURL(/\/admin\/letters\/email$/);
  });
});
