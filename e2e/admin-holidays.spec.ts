import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Holidays & seasons unified switches", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("header On/Off switch and Live block switch share the unified Settings Kit track style", async ({
    page,
  }) => {
    let holidayEnabled = true;
    await page.route(/\/api\/admin\/holidays(\?|$)/, async (route) => {
      await route.fulfill({
        json: {
          items: [
            {
              id: "winter-solstice",
              name: "Winter Solstice",
              kind: "fixed",
              month: 12,
              day: 21,
              movable_rule: null,
              pre_shoulder_days: 14,
              post_shoulder_days: 3,
              search_terms: ["winter", "snow"],
              enabled: holidayEnabled,
              is_builtin: true,
              schedule_publish: true,
              sort_order: 0,
              grounding_date: "2026-12-21",
              grounding_date_label: "Dec 21, 2026",
            },
          ],
        },
      });
    });
    await page.route("**/api/admin/holidays/winter-solstice", async (route) => {
      if (route.request().method() === "PATCH") {
        const body = route.request().postDataJSON() as { enabled?: boolean };
        if (typeof body.enabled === "boolean") holidayEnabled = body.enabled;
        await route.fulfill({
          json: {
            id: "winter-solstice",
            name: "Winter Solstice",
            kind: "fixed",
            month: 12,
            day: 21,
            movable_rule: null,
            pre_shoulder_days: 14,
            post_shoulder_days: 3,
            search_terms: ["winter", "snow"],
            enabled: holidayEnabled,
            is_builtin: true,
            schedule_publish: true,
            sort_order: 0,
            grounding_date: "2026-12-21",
            grounding_date_label: "Dec 21, 2026",
          },
        });
        return;
      }
      await route.continue();
    });
    await page.route("**/api/admin/holidays/winter-solstice/preview**", async (route) => {
      await route.fulfill({ json: { items: [], total: 0 } });
    });
    await page.route("**/api/admin/holidays-schedule", async (route) => {
      await route.fulfill({ json: { windows: [] } });
    });

    await page.goto("/admin/holidays");
    await expect(page.getByTestId("holiday-enabled-toggle")).toBeVisible({ timeout: 15000 });

    // Switch to the "On Live" tab so both switches are visible at the same time.
    await page.getByTestId("holiday-tab-live").click();
    await expect(page.getByTestId("holiday-schedule-toggle")).toBeVisible();

    const headerTrack = page.getByTestId("holiday-enabled-toggle").locator(".kit-switch-track");
    const liveTrack = page.getByTestId("holiday-schedule-toggle").locator(".settings-switch-track");
    await expect(headerTrack).toBeVisible();
    await expect(liveTrack).toBeVisible();

    // Both checked switches must share identical dimensions and background color (tangerine accent, never green).
    const [headerStyle, liveStyle] = await Promise.all([
      headerTrack.evaluate((el) => {
        const cs = getComputedStyle(el);
        return { bg: cs.backgroundColor, width: cs.width, height: cs.height };
      }),
      liveTrack.evaluate((el) => {
        const cs = getComputedStyle(el);
        return { bg: cs.backgroundColor, width: cs.width, height: cs.height };
      }),
    ]);
    expect(headerStyle).toEqual(liveStyle);
  });
});
