import { expect, test } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

const ALPHA_ITEM = {
  id: "rk-alpha-1",
  rating_key: "rk-alpha-1",
  tmdb_id: 91001,
  media_type: "movie",
  title: "Sample Film Alpha",
  year: 2024,
  poster_url: "",
  in_library: true,
};

const BETA_ITEM = {
  id: "rk-beta-2",
  rating_key: "rk-beta-2",
  tmdb_id: 91002,
  media_type: "movie",
  title: "Sample Film Beta",
  year: 2025,
  poster_url: "",
  in_library: true,
};

test.describe("Mini detail delete evicts rail card", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      plex_enabled: true,
      llm_configured: true,
      user: {
        id: "owner-1",
        display_name: "Owner",
        role: "owner",
        ui_theme: "lights_down",
      },
    });
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          authenticated: true,
          multi_user_enabled: true,
          user: {
            id: "owner-1",
            display_name: "Owner",
            role: "owner",
            ui_theme: "lights_down",
          },
        }),
      }),
    );

    await page.route("**/api/library/feeds/hub**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          warming: false,
          curator: { name: "Curator", initial: "C" },
          rails: {
            recently_added: {
              items: [ALPHA_ITEM, BETA_ITEM],
              total: 2,
            },
            for_you: {
              items: [ALPHA_ITEM, BETA_ITEM],
              total: 2,
            },
          },
        }),
      }),
    );

    await page.route("**/api/library/feeds/pick-for-me**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [BETA_ITEM] }),
      }),
    );

    await page.route("**/api/library/feeds/new-episodes**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [] }),
      }),
    );

    await page.route("**/api/title/movie/**", (route) => {
      if (route.request().url().includes("/relations")) {
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ items: [] }),
        });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...ALPHA_ITEM,
          overview: "A placeholder film used to verify mini detail deletion.",
          runtime_minutes: 102,
          genres: ["Drama"],
          cast: [],
          directors: [],
        }),
      });
    });

    await page.route("**/api/library/items/delete", async (route) => {
      const body = route.request().postDataJSON() as { stream?: boolean; mode?: string };
      if (body?.stream) {
        const lines = [
          JSON.stringify({
            type: "start",
            mode: body.mode || "index",
            total: 1,
            items: [{ rating_key: "rk-alpha-1", title: "Sample Film Alpha", status: "waiting" }],
          }),
          JSON.stringify({
            type: "complete",
            result: {
              mode: body.mode || "index",
              deleted: 1,
              errors: [],
              results: [
                {
                  rating_key: "rk-alpha-1",
                  title: "Sample Film Alpha",
                  index_deleted: true,
                  note: "Removed from the Projectionist index.",
                },
              ],
              totals: { bytes_freed: 0, files_removed: 0 },
            },
          }),
        ].join("\n");
        return route.fulfill({
          status: 200,
          contentType: "application/x-ndjson",
          body: `${lines}\n`,
        });
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ mode: body?.mode || "index", deleted: 1, errors: [] }),
      });
    });
  });

  test("deleting from mini detail immediately removes the card from Explore rails and closes the drawer", async ({
    page,
  }) => {
    await page.goto("/explore");
    const rail = page.getByTestId("ex-section-new");
    await expect(rail).toBeVisible();
    await expect(rail.locator(".ex-card-title", { hasText: "Sample Film Alpha" })).toBeVisible();
    await expect(rail.locator(".ex-card-title", { hasText: "Sample Film Beta" })).toBeVisible();

    // Open mini detail from the rail card.
    await rail.getByRole("link", { name: /Sample Film Alpha/i }).first().click();
    const drawer = page.getByTestId("title-detail-drawer");
    await expect(drawer).toBeVisible();
    await expect(drawer.getByTestId("watch-trailer-button")).toHaveAttribute(
      "href",
      "https://www.themoviedb.org/movie/91001/videos?active_nav_item=Trailers",
    );

    // Delete from the mini detail overflow menu.
    await drawer.getByTestId("title-detail-cta-more").click();
    await page.getByTestId("title-detail-delete-button").click();
    await expect(page.getByTestId("bulk-library-delete-dialog")).toBeVisible();
    await page.getByRole("textbox", { name: /Type DELETE to confirm/i }).fill("DELETE");
    await page.getByTestId("bulk-library-delete-confirm").click();

    // Summary opens; the rail card is ALREADY gone behind the modal.
    await expect(page.getByTestId("removal-summary-dialog")).toBeVisible();
    await expect(rail.locator(".ex-card-title", { hasText: "Sample Film Alpha" })).toHaveCount(0);
    await expect(rail.locator(".ex-card-title", { hasText: "Sample Film Beta" })).toBeVisible();

    // Also evicted from the For you rail and Explore hub sessionStorage cache.
    const forYouRail = page.getByTestId("ex-section-for-you");
    await expect(forYouRail.locator(".ex-card-title", { hasText: "Sample Film Alpha" })).toHaveCount(0);
    const cachedRaw = await page.evaluate(() => sessionStorage.getItem("projectionist.exploreHub.v1"));
    expect(cachedRaw || "").not.toContain("rk-alpha-1");

    // Closing the summary closes the mini detail drawer cleanly.
    await page.getByTestId("removal-summary-done").click();
    await expect(drawer).toHaveCount(0);
  });
});
