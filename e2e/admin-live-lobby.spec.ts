/**
 * Live & Lobby is six sub-pages. Each opens with a status strip and hides Coming soon.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Live & Lobby", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
    await page.route("**/api/admin/live/weather", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as Record<string, unknown>;
        await route.fulfill({
          json: {
            narration: { enabled: body.narration_enabled !== false, installed: true, engine: "kokoro", voice: "af_heart", rate: 1, engines: [] },
            headlines_enabled: body.headlines_enabled !== false,
            youth_headlines: Boolean(body.youth_headlines),
          },
        });
        return;
      }
      await route.fulfill({
        json: {
          narration: {
            enabled: true,
            installed: true,
            engine: "kokoro",
            voice: "af_heart",
            rate: 1,
            engines: [{ id: "kokoro", label: "Kokoro", voices: [{ id: "af_heart", label: "Heart" }] }],
          },
          headlines_enabled: true,
          youth_headlines: false,
          windy_api_key_set: false,
          muzak_folder: "",
          muzak_note:
            "No music folder is set — the forecast plays with no soundtrack. The owner can choose one under Admin → Live & Lobby → Weather Channel.",
        },
      });
    });
    await page.route("**/api/admin/live/media-browser**", (route) =>
      route.fulfill({ json: { path: "", parent: null, entries: [], note: "" } }),
    );
    await page.route("**/api/admin/live-ota/settings", async (route) => {
      if (route.request().method() === "PATCH") {
        const body = route.request().postDataJSON() as Record<string, unknown>;
        await route.fulfill({
          json: {
            live_ota: {
              max_concurrent_streams: 2,
              remote_default_quality: "medium",
              remote_upload_budget_mbps: 10,
              remote_streams_per_member: 2,
              idle_stop_seconds: 30,
              guide_order: body.guide_order || "by_number",
              psip_sweep: true,
              discovery_cidrs: [],
              youth_unrated: body.youth_unrated === "block" ? "block" : "allow",
            },
          },
        });
        return;
      }
      await route.fulfill({
        json: {
          live_ota: {
            max_concurrent_streams: 2,
            remote_default_quality: "medium",
            remote_upload_budget_mbps: 10,
            remote_streams_per_member: 2,
            idle_stop_seconds: 30,
            guide_order: "by_number",
            psip_sweep: true,
            discovery_cidrs: [],
          },
        },
      });
    });
  });

  test("each Live & Lobby sub-page opens, has a status strip, and has no Coming soon", async ({ page }) => {
    await page.goto("/admin/live/channels");
    await expect(page.getByTestId("live-channels-status")).toBeVisible();
    await expect(page.getByTestId("live-channels-enabled-toggle")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/live/antenna");
    await expect(page.getByTestId("live-antenna-status")).toBeVisible();
    await expect(page.getByTestId("admin-antenna-switch")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/live/filler");
    await expect(page.getByTestId("live-filler-status")).toBeVisible();
    await expect(page.getByTestId("preroll-live-card")).toBeVisible();
    await expect(page.getByTestId("live-channels-filler-editor")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/live/weather");
    await expect(page.getByTestId("live-weather-status")).toBeVisible();
    await expect(page.getByTestId("weather-narration-panel")).toBeVisible();
    await expect(page.getByTestId("live-muzak-folder")).toBeVisible();
    await expect(page.getByTestId("live-muzak-path")).toBeVisible();
    await expect(page.getByTestId("live-muzak-shuffle")).toHaveText("Plays in random order.");
    await expect(page.getByTestId("live-muzak-note")).toContainText("no soundtrack");
    await expect(page.locator("body")).not.toContainText("Coming soon");
    await expect(page.locator("body")).not.toContainText("Shuffle");

    await page.goto("/admin/live/lobby");
    await expect(page.getByTestId("live-lobby-status")).toBeVisible();
    await expect(page.getByTestId("lobby-theater-panel")).toBeVisible();
    await expect(page.getByTestId("lobby-weather-card")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/live/holidays");
    await expect(page.getByTestId("live-holidays-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("owner changes one real setting on each Live & Lobby page", async ({ page }) => {
    await page.goto("/admin/live/channels");
    const live = page.getByTestId("live-channels-enabled-toggle").locator("input");
    if (await live.isChecked()) {
      await page.getByTestId("live-channels-enabled-toggle").locator("label").click();
      await page.getByRole("button", { name: "Turn off" }).click();
      await expect(live).not.toBeChecked();
    } else {
      await page.getByTestId("live-channels-enabled-toggle").locator("label").click();
      await expect(live).toBeChecked();
    }

    await page.goto("/admin/live/antenna");
    await page.getByTestId("admin-antenna-switch").locator("label.settings-switch").click();
    await expect(page.getByTestId("admin-antenna-switch-input")).toBeChecked();
    await expect(page.getByRole("link", { name: "People → Youth" })).toBeVisible();
    await page.getByTestId("admin-antenna-more").locator("summary").click();
    await page.getByTestId("antenna-guide-order").selectOption("antenna_first");
    await expect(page.getByTestId("admin-antenna-more-saved")).toHaveText("Saved antenna settings.");

    await page.goto("/admin/people/youth");
    await page.getByTestId("youth-antenna-unrated").selectOption("block");
    await expect(page.getByTestId("youth-settings-status")).toContainText("hide antenna programmes");

    await page.goto("/admin/live/filler");
    await page.getByTestId("preroll-live-enabled").locator("label").click();
    await expect(page.getByTestId("preroll-live-enabled").locator("input")).not.toBeChecked();

    await page.goto("/admin/live/weather");
    const narration = page.getByTestId("weather-narration-enabled");
    await expect(narration).toBeChecked();
    await narration.locator("xpath=ancestor::label[1]").click();
    await expect(narration).not.toBeChecked();

    await page.goto("/admin/live/lobby");
    await page.getByTestId("lobby-orientation").selectOption("portrait");
    await page.getByTestId("lobby-save").click();
    await expect(page.getByTestId("lobby-orientation")).toHaveValue("portrait");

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
    await page.goto("/admin/live/holidays");
    const holidaySwitch = page.getByTestId("holiday-enabled-toggle").locator("input");
    await expect(holidaySwitch).toBeChecked();
    await page.getByTestId("holiday-enabled-toggle").locator(".kit-switch-track").click();
    await expect(holidaySwitch).not.toBeChecked();
  });

  test("old Live tab address still opens Antenna", async ({ page }) => {
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const resp = await route.fetch();
      const body = await resp.json();
      body.features = { ...(body.features || {}), live_channels_enabled: true, live_ota_enabled: true };
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    });
    await page.goto("/admin/live-channels?tab=antenna");
    await expect(page).toHaveURL(/\/admin\/live\/antenna/);
    await expect(page.getByTestId("live-antenna-status")).toBeVisible();
  });
});
