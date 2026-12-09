import { expect, test } from "@playwright/test";
import { mockCuratorApis, mockExploreHubPayload, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Explore hub", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("loads Explore rails, Related titles hub, and opens full title detail", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/explore");
    await expect(page.getByTestId("explore-page")).toBeVisible();
    await expect(page.getByTestId("ex-new-root")).toBeVisible();
    await expect(page.getByTestId("ex-section-new")).toBeVisible();
    await expect(page.getByTestId("ex-section-new")).toContainText("Alien");

    await page.getByTestId("ex-header").getByRole("link", { name: "Related titles" }).click();
    await expect(page).toHaveURL(/\/explore\/related$/);
    await expect(page.getByTestId("related-titles-page")).toBeVisible();
    await expect(page.getByTestId("related-title-seed")).toBeVisible();
    await page.goto("/explore/plot-lab");
    await expect(page).toHaveURL(/\/explore\/related$/);

    await page.goto("/explore");
    await page.getByTestId("ex-section-new").getByRole("link", { name: /Alien/ }).first().click();
    await expect(page.getByTestId("title-detail-drawer")).toBeVisible();
    await page.getByTestId("title-detail-open-full").click();
    await expect(page).toHaveURL(/\/title\/movie\/348/);
    await expect(page.getByTestId("td-new-root")).toBeVisible();
  });

  test("a poster with art is visible on Explore", async ({ page }) => {
    const art = "/api/library/art/movie/348?id_type=tmdb&kind=poster";
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64",
    );
    const payload = mockExploreHubPayload();
    payload.rails.recently_added.items[0].poster_url = art;
    await page.route("**/api/library/art/**", async (route) => {
      await route.fulfill({ status: 200, contentType: "image/png", body: png });
    });
    await page.route("**/api/library/feeds/hub**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(payload),
      });
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/explore");
    const section = page.getByTestId("ex-section-new");
    await expect(section).toBeVisible();
    await section.scrollIntoViewIfNeeded();
    await expect.poll(async () =>
      section.evaluate((node, relative) => {
        const img = [...node.querySelectorAll("img")].find((el) => el.getAttribute("src") === relative);
        if (!img || img.naturalWidth <= 0) return "hidden";
        return getComputedStyle(img).opacity;
      }, art),
    ).toBe("1");
  });

  test("Continue Watching shows the picture when the feed has art", async ({ page }) => {
    const art = "/api/library/art/movie/29705?id_type=tmdb&kind=poster";
    const png = Buffer.from(
      "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      "base64",
    );
    const item = {
      id: 9,
      title: "Example Tunnel Film",
      year: 1935,
      media_type: "movie",
      tmdb_id: 29705,
      rating_key: "29705",
      in_library: true,
      poster_url: art,
      view_offset_ms: 120000,
      duration_ms: 5400000,
      resume_label: "22% watched",
      card_kind: "continue_watching",
    };
    const rail = {
      feed: "continue-watching",
      total: 1,
      note: null,
      items: [item],
    };
    const payload = mockExploreHubPayload({ rails: { continue_watching: rail } });
    await page.route("**/api/library/art/**", async (route) => {
      await route.fulfill({ status: 200, contentType: "image/png", body: png });
    });
    await page.route("**/api/library/feeds/hub**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(payload),
      });
    });
    await page.route("**/api/library/feeds/continue-watching**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(rail),
      });
    });

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/explore");
    const card = page.getByTestId("ex-continue-card-resume").first();
    await expect(card).toBeVisible();
    await card.scrollIntoViewIfNeeded();
    const img = card.locator("img").first();
    await expect(img).toHaveCount(1);
    await expect.poll(async () =>
      img.evaluate((node) => {
        const image = node as HTMLImageElement;
        if (image.naturalWidth <= 0) return "hidden";
        return getComputedStyle(image).opacity;
      }),
    ).toBe("1");
  });

  test("top nav keeps a solid fill on Explore", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/explore");
    await expect(page.getByTestId("ex-section-new")).toBeVisible();
    const nav = page.getByTestId("primary-topbar");
    await expect(nav).toBeVisible();
    const paint = await nav.evaluate((node) => getComputedStyle(node).backgroundColor);
    expect(paint).not.toBe("rgba(0, 0, 0, 0)");
  });

  test("deep-linked facet walls use shared browse controls", async ({ page }) => {
    await page.goto("/explore?genre=Sci-Fi");

    const facet = page.getByTestId("explore-section-facet-filter");
    await expect(facet).toContainText("Genre: Sci-Fi");
    await expect(page.getByTestId("explore-facet-toolbar").getByTestId("media-browse-controls")).toBeVisible();
    await expect(page.getByTestId("explore-facet-wall").getByTestId("explore-facet-title-card")).toContainText("Alien");

    await page.getByRole("button", { name: "List" }).click();
    await expect(page).toHaveURL(/genre=Sci-Fi.*view=list|view=list.*genre=Sci-Fi/);

    await page.getByRole("button", { name: "Export CSV" }).click();
    await expect(page.getByRole("button", { name: "Current page · visible columns" })).toBeVisible();
  });
});
