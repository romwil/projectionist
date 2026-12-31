import { expect, test } from "@playwright/test";
import { mockCuratorApis, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

const LOCKED = {
  rating_key: "rk-night",
  title: "Night Harbor",
  year: 2001,
  media_type: "movie",
  content_rating: "R",
  poster_url: "",
  locked: true,
  youth_ask: true,
  above_limit_label: "above your limit (PG)",
};

test.describe("Youth locked Search stubs", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({
        json: {
          user: {
            id: "youth-1",
            display_name: "Sam",
            role: "member",
            is_youth: true,
            youth_above_limit: "locked",
            youth_max_rating: "PG",
            youth_owner_name: "Alex Owner",
          },
        },
      }),
    );
    await page.route("**/api/features", (route) =>
      route.fulfill({
        json: {
          multi_user_enabled: true,
          authenticated: true,
          user: {
            id: "youth-1",
            display_name: "Sam",
            role: "member",
            is_youth: true,
            youth_above_limit: "locked",
            youth_owner_name: "Alex Owner",
          },
          features: { multi_user_enabled: true },
          capabilities: {},
        },
      }),
    );
  });

  test("a locked stub offers Ask and does not open the title", async ({ page }) => {
    let asked: Record<string, unknown> | null = null;
    await page.route("**/api/library/query**", async (route) => {
      await route.fulfill({
        json: { items: [LOCKED], returned: 1, total_matched: 1, total_library: 1 },
      });
    });
    await page.route("**/api/search/external**", (route) =>
      route.fulfill({ json: { items: [], total: 0 } }),
    );
    await page.route("**/api/library/aggregate**", (route) =>
      route.fulfill({ json: { field: "genre", buckets: [] } }),
    );
    await page.route("**/api/youth/asks", async (route) => {
      if (route.request().method() === "POST") {
        asked = route.request().postDataJSON() as Record<string, unknown>;
        await route.fulfill({ json: { id: "ask-1", status: "pending", created: true } });
        return;
      }
      await route.fulfill({ json: { asks: [] } });
    });

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/search?q=night");
    const stub = page.getByTestId("search-top-match-locked");
    await expect(stub).toBeVisible();
    await expect(stub).toContainText("Night Harbor");
    await expect(stub).toContainText("Locked");
    await expect(stub).toContainText("above your limit (PG)");
    await expect(stub.getByRole("link")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Ask Alex Owner" })).toBeVisible();
    await page.getByRole("button", { name: "Ask Alex Owner" }).click();
    await expect(page.getByTestId("youth-ask-sent")).toContainText("Asked Alex Owner");
    expect(asked).toEqual({ rating_key: "rk-night" });
  });

  test("phone layout keeps the locked stub and Ask", async ({ page }) => {
    await page.route("**/api/library/query**", (route) =>
      route.fulfill({ json: { items: [LOCKED], returned: 1, total_matched: 1, total_library: 1 } }),
    );
    await page.route("**/api/search/external**", (route) =>
      route.fulfill({ json: { items: [], total: 0 } }),
    );
    await page.route("**/api/library/aggregate**", (route) =>
      route.fulfill({ json: { field: "genre", buckets: [] } }),
    );
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/search?q=night");
    const stub = page.getByTestId("search-top-match-locked");
    await expect(stub).toBeVisible();
    await expect(page.getByRole("button", { name: "Ask Alex Owner" })).toBeVisible();
    await expect(stub.getByRole("link")).toHaveCount(0);
  });
});
