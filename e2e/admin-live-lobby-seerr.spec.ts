import { test, expect } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Live, Lobby & Weather, and Seerr (board rebuild)", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("Live page renders channels board table, actions, and Filler/Schedule cards", async ({ page }) => {
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() === "GET") {
        const resp = await route.fetch();
        const body = await resp.json();
        body.features = { ...(body.features || {}), live_channels_enabled: true };
        body.live = { ...(body.live || {}), filler_paths: ["/data/filler/commercials"], pad_flex: true };
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
        return;
      }
      await route.continue();
    });
    await page.route("**/api/admin/live-channels/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: true,
          ready: true,
          channels: [
            {
              id: "ch-1",
              number: 1,
              name: "Weather Channel",
              kind: "weather",
              source_summary: "Weather forecast + headlines",
              now_playing: { title: "Local forecast" },
              health: "ok",
              program_count: 12,
            },
            {
              id: "ch-7",
              number: 7,
              name: "Friday Noir",
              collection_title: "Noir Favorites",
              now_playing: { title: "Sample Classic" },
              health: "ok",
              program_count: 8,
            },
          ],
        }),
      });
    });

    await page.goto("/admin/live-channels");
    await expect(page.getByTestId("live-board-summary")).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("live-board-rebuild")).toBeVisible();
    await expect(page.getByTestId("live-board-new-channel")).toBeVisible();
    await expect(page.getByTestId("live-channels-board-table")).toContainText("Friday Noir");
    await expect(page.getByTestId("live-channels-board-table")).toContainText("Collection · Noir Favorites");
    await expect(page.getByTestId("live-board-cards")).toContainText("/data/filler/commercials");

    await page.getByTestId("live-board-new-channel").click();
    await expect(page.getByTestId("live-channels-settings")).toBeVisible();
  });

  test("Lobby & Weather page renders 2-column layout with Lobby, Music, and Weather narration", async ({ page }) => {
    let weatherState = {
      narration: {
        enabled: true,
        installed: true,
        downloading: false,
        download_bytes: 120_000_000,
        engine: "kokoro",
        voice: "af_heart",
        rate: 1,
        engines: [
          {
            id: "kokoro",
            label: "Kokoro (default, most natural)",
            voices: [{ id: "af_heart", label: "Heart — warm, American" }],
          },
        ],
      },
      headlines_enabled: true,
      youth_headlines: false,
      windy_api_key_set: false,
      llm_configured: true,
      previews: [],
    };
    await page.route("**/api/admin/live/weather", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as Record<string, unknown>;
        if (typeof body.narration_enabled === "boolean") {
          weatherState = {
            ...weatherState,
            narration: { ...weatherState.narration, enabled: body.narration_enabled },
          };
        }
        if (typeof body.headlines_enabled === "boolean") {
          weatherState = { ...weatherState, headlines_enabled: body.headlines_enabled };
        }
        if (typeof body.youth_headlines === "boolean") {
          weatherState = { ...weatherState, youth_headlines: body.youth_headlines };
        }
        await route.fulfill({ json: weatherState });
        return;
      }
      await route.fulfill({ json: weatherState });
    });

    await page.goto("/admin/lobby");
    await expect(page.getByRole("heading", { name: "Lobby & Weather Channel" })).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("lobby-theater-panel")).toBeVisible();
    await expect(page.getByTestId("lobby-music-card")).toBeVisible();
    await expect(page.getByTestId("lobby-weather-card")).toBeVisible();
    await expect(page.getByTestId("lobby-open-kiosk")).toBeVisible();
    await expect(page.getByTestId("lobby-copy-url")).toBeVisible();

    // No duplicate visible "Enable lobby display" label next to the toggle switch.
    const lobbyToggleLabel = page
      .getByTestId("lobby-enabled-toggle")
      .locator(".settings-switch-label");
    await expect(lobbyToggleLabel).toHaveClass(/sr-only/);

    // Weather narration card uses unified Settings Kit switches (no raw unstyled checkboxes) and no duplicate h3 heading.
    const weatherCard = page.getByTestId("lobby-weather-card");
    await expect(weatherCard.locator("h3.wx-title")).toHaveCount(0);
    await expect(weatherCard.locator("label.checkbox-row")).toHaveCount(0);
    for (const id of [
      "weather-narration-enabled",
      "weather-headlines-enabled",
      "weather-youth-headlines",
    ]) {
      const sw = page.getByTestId(id);
      await expect(sw).toHaveAttribute("role", "switch");
      await expect(sw.locator("xpath=ancestor::label[contains(@class,'kit-switch')]")).toHaveCount(1);
    }

    // Toggling Weather narration switch persists state cleanly.
    const narrationSwitch = page.getByTestId("weather-narration-enabled");
    await expect(narrationSwitch).toBeChecked();
    await narrationSwitch.locator("xpath=ancestor::label[1]").click();
    await expect(narrationSwitch).not.toBeChecked();

    await page.getByTestId("lobby-save").click();
  });

  test("Seerr page renders server and Requests cards without overflow on mobile", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/admin/seerr");
    await expect(page.getByTestId("seerr-settings")).toBeVisible({ timeout: 15000 });
    await expect(page.getByTestId("seerr-server-card")).toBeVisible();
    await expect(page.getByTestId("seerr-requests-card")).toBeVisible();
    await expect(page.getByTestId("seerr-url")).toBeVisible();
    await expect(page.getByTestId("verify-seerr")).toBeVisible();

    for (const testId of ["seerr-enabled-toggle", "seerr-link-on-login", "seerr-require-linked-user"]) {
      await expect(page.getByTestId(testId).locator(".settings-switch-label")).toHaveClass(/sr-only/);
    }

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(4);
  });
});
