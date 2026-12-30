/**
 * Watching is four sub-pages. Each opens with a status strip.
 * Away address and proxy live on System → Network.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Admin Watching", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockAuthUser(page, {
      id: "owner-1",
      display_name: "Household Owner",
      role: "owner",
      default_page: "explore",
    });
    await page.route("**/api/playback/playability**", (route) =>
      route.fulfill({ json: { running: false, profiles: [], message: "No playability report yet." } }),
    );
    await page.route("**/api/playback/copies**", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { overnight?: boolean; budget_gib?: number };
        await route.fulfill({
          json: {
            overnight: Boolean(body.overnight),
            budget_bytes: Math.round(Number(body.budget_gib || 200) * 1024 * 1024 * 1024),
            used_bytes: 0,
            queue: [],
          },
        });
        return;
      }
      await route.fulfill({
        json: { overnight: false, budget_bytes: 200 * 1024 * 1024 * 1024, used_bytes: 0, queue: [] },
      });
    });
    await page.route("**/api/playback/quality-ceiling", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { quality_ceiling?: string };
        await route.fulfill({ json: { quality_ceiling: body.quality_ceiling || "1080p" } });
        return;
      }
      await route.fulfill({ json: { quality_ceiling: "1080p" } });
    });
    await page.route("**/api/admin/playback/report**", (route) =>
      route.fulfill({ json: { days: 7, clients: {}, top_fallback_titles: [] } }),
    );
    await page.route("**/api/network/public-base-url", async (route) => {
      const body = route.request().postDataJSON() as { public_base_url?: string };
      await route.fulfill({ json: { public_base_url: String(body.public_base_url || "") } });
    });
  });

  test("each Watching sub-page opens, has a status strip, and has no Coming soon", async ({ page }) => {
    await page.goto("/admin/watching/how-it-plays");
    await expect(page.getByTestId("watching-how-it-plays-status")).toBeVisible();
    await expect(page.getByTestId("play-through-mode")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/watching/before-the-film");
    await expect(page.getByTestId("watching-before-the-film-status")).toBeVisible();
    await expect(page.getByTestId("preroll-play-card")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/watching/copies");
    await expect(page.getByTestId("watching-copies-status")).toBeVisible();
    await expect(page.getByTestId("copies-ahead")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/watching/playability");
    await expect(page.getByTestId("watching-playability-status")).toBeVisible();
    await expect(page.getByTestId("household-playability")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("owner changes one real setting on each Watching page", async ({ page }) => {
    await page.goto("/admin/watching/how-it-plays");
    await page.getByTestId("quality-ceiling").selectOption("720p");
    await expect(page.getByTestId("household-playback-status")).toHaveText("Saved the quality ceiling.");

    await page.goto("/admin/watching/before-the-film");
    await page.getByTestId("preroll-play-skip").locator("label").click();
    await expect(page.getByTestId("preroll-play-skip").locator("input")).toBeChecked();

    await page.goto("/admin/watching/copies");
    await page.getByTestId("copies-overnight").locator("label").click();
    await expect(page.getByRole("switch", { name: "Make copies overnight" })).toBeChecked();

    await page.goto("/admin/watching/playability");
    await page.getByTestId("playability-refresh").click();
    await expect(page.getByTestId("household-playability")).toBeVisible();
  });

  test("away address and proxy live on System → Network", async ({ page }) => {
    await page.goto("/admin/system/network");
    await expect(page.getByTestId("system-network-status")).toBeVisible();
    await expect(page.getByTestId("away-address")).toBeVisible();
    await page.getByTestId("away-address").fill("https://films.example");
    await page.getByTestId("away-address-save").click();
    await expect(page.getByTestId("system-network-save-status")).toHaveText("Saved the away address.");
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });
});
