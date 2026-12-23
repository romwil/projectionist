import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function stubSignedInShell(page: Page) {
  await page.addInitScript(() => {
    window.sessionStorage.clear();
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user: {
          id: "member-42",
          display_name: "Owner Member",
          role: "owner",
          auto_confirm_adds: true,
        },
        features: {
          llm_configured: true,
          live_channels_enabled: true,
          live_channels_ready: true,
        },
      }),
    });
  });

  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          llm_configured: true,
          live_channels_enabled: true,
          live_channels_ready: true,
        },
        user: {
          id: "member-42",
          display_name: "Owner Member",
          role: "owner",
          auto_confirm_adds: true,
        },
        capabilities: {},
      }),
    });
  });

  await page.route("**/api/notifications*", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], unread_count: 0 }),
    });
  });
}

test.describe("404 page and offline bar", () => {
  test("404 page shows illustration, kicker, copy, and both links, and stacks below 700px", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await stubSignedInShell(page);
    await page.goto("/missing-reel-route");

    const main = page.getByTestId("not-found-page");
    await expect(main).toBeVisible();
    await expect(main).toHaveAttribute("id", "main");
    await expect(main).toHaveAttribute("tabindex", "-1");

    await expect(main).toContainText("404 · nothing on this reel");
    await expect(
      main.getByRole("heading", { level: 1, name: "This page isn't in the collection" }),
    ).toBeVisible();
    await expect(main).toContainText(
      "The link might be old, or the title was removed from the library. Search for it, or head back to Explore.",
    );

    const exploreLink = main.getByRole("link", { name: "Go to Explore" });
    const searchLink = main.getByRole("link", { name: "Search" });
    await expect(exploreLink).toBeVisible();
    await expect(exploreLink).toHaveAttribute("href", "/explore");
    await expect(searchLink).toBeVisible();
    await expect(searchLink).toHaveAttribute("href", "/search");

    // Desktop: illustration sits to the left of the heading.
    const art = main.getByTestId("projector-illustration");
    const heading = main.getByRole("heading", { level: 1 });
    await expect(art).toBeVisible();
    const desktopArtBox = await art.boundingBox();
    const desktopHeadingBox = await heading.boundingBox();
    expect(desktopArtBox).not.toBeNull();
    expect(desktopHeadingBox).not.toBeNull();
    expect(desktopArtBox!.x + desktopArtBox!.width).toBeLessThanOrEqual(desktopHeadingBox!.x);

    // Zero horizontal overflow at desktop.
    const desktopOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(desktopOverflow).toBe(false);

    // Axe clean in Lights Down and Lights Up.
    const darkAxe = await new AxeBuilder({ page })
      .include('[data-testid="not-found-page"]')
      .analyze();
    const darkSerious = darkAxe.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(darkSerious, JSON.stringify(darkSerious, null, 2)).toEqual([]);

    await page.evaluate(() => {
      document.documentElement.dataset.theme = "lights-up";
    });
    const lightAxe = await new AxeBuilder({ page })
      .include('[data-testid="not-found-page"]')
      .analyze();
    const lightSerious = lightAxe.violations.filter(
      (v) => v.impact === "serious" || v.impact === "critical",
    );
    expect(lightSerious, JSON.stringify(lightSerious, null, 2)).toEqual([]);

    // Below 700px: illustration stacks above the text with zero overflow.
    await page.setViewportSize({ width: 390, height: 844 });
    const phoneArtBox = await art.boundingBox();
    const phoneHeadingBox = await heading.boundingBox();
    expect(phoneArtBox).not.toBeNull();
    expect(phoneHeadingBox).not.toBeNull();
    expect(phoneArtBox!.y + phoneArtBox!.height).toBeLessThanOrEqual(phoneHeadingBox!.y + 2);

    const phoneOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(phoneOverflow).toBe(false);
  });

  test("offline bar appears under the top bar when offline and hides when back online", async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await stubSignedInShell(page);
    await page.goto("/missing-reel-route");

    const topbar = page.getByTestId("primary-topbar");
    const offlineBar = page.getByTestId("offline-bar");

    await expect(topbar).toBeVisible();
    await expect(offlineBar).toHaveCount(0);

    await context.setOffline(true);
    await expect(offlineBar).toBeVisible();
    await expect(offlineBar).toHaveAttribute("role", "status");
    await expect(offlineBar).toContainText("Can’t reach Projectionist");
    await expect(page.getByTestId("offline-bar-meta")).toContainText(/last seen \d{2}:\d{2} · (retry \d:\d{2}|retrying…)/);
    await expect(page.getByTestId("offline-bar-retry")).toBeVisible();

    const topbarBox = await topbar.boundingBox();
    const barBox = await offlineBar.boundingBox();
    expect(topbarBox).not.toBeNull();
    expect(barBox).not.toBeNull();
    expect(Math.round(barBox!.height)).toBeGreaterThanOrEqual(44);
    expect(Math.round(barBox!.y)).toBeGreaterThanOrEqual(
      Math.round(topbarBox!.y + topbarBox!.height) - 1,
    );

    await context.setOffline(false);
    await expect(offlineBar).toHaveCount(0);
  });

  test("losing the connection while code loads keeps the app, and the next page opens once back", async ({
    page,
    context,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await stubSignedInShell(page);
    // The shell preloads the title drawer. Hold it, so the connection drops mid-download.
    let preloading = false;
    let drop = () => {};
    const connectionDrops = new Promise<void>((resolve) => {
      drop = resolve;
    });
    await page.route("**/assets/TitleDetailDrawer-*.js", async (route) => {
      if (preloading) return route.continue();
      preloading = true;
      await connectionDrops;
      return route.abort("internetdisconnected");
    });

    await page.goto("/missing-reel-route");
    await expect(page.getByTestId("not-found-page")).toBeVisible();
    await expect.poll(() => preloading).toBe(true);
    await context.setOffline(true);
    drop();
    await page.waitForTimeout(1000);
    await expect(page.getByTestId("offline-bar")).toBeVisible();
    await expect(page.getByTestId("not-found-page")).toBeVisible();

    // A page whose code is not here yet waits, with the bar up, then opens.
    await page.getByTestId("primary-topbar").getByRole("link", { name: "Library" }).click();
    await expect(page).toHaveURL(/\/library/);
    await page.waitForTimeout(500);
    await expect(page.getByTestId("offline-bar")).toBeVisible();
    await context.setOffline(false);
    await expect(page.getByTestId("not-found-page")).toHaveCount(0);
    await expect(page.getByTestId("primary-topbar")).toBeVisible();
  });
});
