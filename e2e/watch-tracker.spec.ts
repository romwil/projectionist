import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Watch tracker", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("shows user-scoped watch summary count and date on title detail", async ({ page }) => {
    await page.route("**/api/title/movie/78**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Blade Runner",
          year: 1982,
          tmdb_id: 78,
          overview: "A blade runner must pursue replicants.",
          in_library: true,
          rating_key: "plex-78",
          view_count: 3,
          user_watch_summary: {
            watch_count: 2,
            last_watched_at: 1_704_067_800,
          },
          genres: ["Science Fiction"],
        }),
      });
    });

    await page.goto("/title/movie/78");

    const watched = page.getByTestId("td-detail-watched");
    await expect(watched).toBeVisible();
    await expect(watched).toContainText("2 times");
  });

  test("falls back to Plex view_count when user_watch_summary is absent", async ({ page }) => {
    await page.route("**/api/title/movie/78**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Blade Runner",
          year: 1982,
          tmdb_id: 78,
          overview: "A blade runner must pursue replicants.",
          in_library: true,
          rating_key: "plex-78",
          view_count: 3,
          genres: ["Science Fiction"],
        }),
      });
    });

    await page.goto("/title/movie/78");

    const watched = page.getByTestId("td-detail-watched");
    await expect(watched).toBeVisible();
    await expect(watched).toContainText("3 times");
  });
});
