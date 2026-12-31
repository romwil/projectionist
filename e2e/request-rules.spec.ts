import { expect, test } from "@playwright/test";
import { mockCuratorApis, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Request rules", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
  });

  test("Requests page shows hold, limit, and Youth rules", async ({ page }) => {
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() !== "GET") {
        await route.continue();
        return;
      }
      const resp = await route.fetch();
      const body = await resp.json();
      body.features = { ...(body.features || {}), seerr_enabled: true, multi_user_enabled: true };
      body.requests = { adults: "direct", monthly_limit: 5, youth: "hold" };
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.route("**/api/requests/held", (route) =>
      route.fulfill({
        json: {
          count: 1,
          held: [
            {
              id: "held-1",
              title: "Sunny Day",
              requester_name: "Jordan",
              count_line: "2 of 5 requests this month",
            },
          ],
        },
      }),
    );
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/admin/library/requests");
    await expect(page.getByTestId("request-rules-card")).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("requests-adults")).toHaveValue("direct");
    await expect(page.getByTestId("requests-monthly-limit")).toHaveValue("5");
    await expect(page.getByTestId("requests-youth")).toHaveValue("hold");
    await expect(page.getByTestId("held-request-held-1")).toBeVisible();
    await expect(page.getByText("2 of 5 requests this month")).toBeVisible();
    await expect(page.getByRole("button", { name: "Send to Seerr" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Decline" })).toBeVisible();
  });

  test("a member sees remaining requests where they request", async ({ page }) => {
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({
        json: { user: { id: "adult-1", display_name: "Jordan", role: "member", is_youth: false } },
      }),
    );
    await page.route("**/api/features", (route) =>
      route.fulfill({
        json: {
          multi_user_enabled: true,
          authenticated: true,
          user: { id: "adult-1", display_name: "Jordan", role: "member", is_youth: false },
          features: { multi_user_enabled: true, seerr_enabled: true },
          request_path: "seerr",
          capabilities: {},
        },
      }),
    );
    await page.route("**/api/me/request-rules", (route) =>
      route.fulfill({
        json: {
          owner: false,
          limit: 5,
          used: 3,
          remaining: 2,
          remaining_copy: "2 of 5 left this month",
          owner_name: "Alex Owner",
          held: [],
        },
      }),
    );
    await page.route("**/api/library/query**", (route) =>
      route.fulfill({ json: { items: [], returned: 0, total_matched: 0, total_library: 0 } }),
    );
    await page.route("**/api/search/external**", (route) =>
      route.fulfill({
        json: {
          items: [
            {
              title: "Sunny Day",
              year: 2001,
              media_type: "movie",
              tmdb_id: 202,
              content_rating: "PG",
            },
          ],
          total: 1,
        },
      }),
    );
    await page.goto("/search?q=sunny");
    await page.getByRole("button", { name: "Search beyond →" }).click();
    await expect(page.getByTestId("request-remaining")).toContainText("2 of 5 left this month", {
      timeout: 15000,
    });
    await expect(page.locator(".sr-card__title", { hasText: "Sunny Day" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Request →" })).toBeVisible();
  });
});
