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
        body.live = { ...(body.live || {}), filler_binds: ["/media/filler/commercials:/data/filler/commercials:ro"] };
        body.tunarr = { ...(body.tunarr || {}), pad_flex_max_minutes: 15 };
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
              youth_safe: true,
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
    await expect(page.getByTestId("live-board-filler-folders")).toHaveText("commercials");
    await expect(page.getByTestId("live-board-padding")).toContainText("up to 15 min");
    await expect(page.getByTestId("live-board-youth")).toContainText("1 channel is marked youth-safe");
    await expect(page.getByRole("switch", { name: /Restock after each library sync/i })).toBeChecked();
    await expect(page.getByTestId("live-board-cards")).not.toContainText("Coming soon");

    // Rebuild all rebuilds every channel, not just the first.
    let refillAllCalls = 0;
    await page.route("**/api/admin/live-channels/refill-all", async (route) => {
      refillAllCalls += 1;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true, rebuilt: 2, total: 2, errors: [], message: "Rebuilt 2 of 2 channels." }),
      });
    });
    await page.getByTestId("live-board-rebuild").click();
    await page.getByRole("button", { name: "Rebuild all" }).last().click();
    await expect.poll(() => refillAllCalls).toBe(1);
    await expect(page.getByText("Rebuilt 2 of 2 channels.")).toBeVisible();

    await page.getByTestId("live-board-new-channel").click();
    await expect(page.getByTestId("live-channels-settings")).toBeVisible();
  });

  test("Channel settings enables Curator LLM fill when household LLM is configured, uses kit switches, and saves cleanly", async ({ page }) => {
    let savedPatch: Record<string, unknown> | null = null;
    await page.route("**/api/settings", async (route) => {
      const method = route.request().method();
      if (method === "GET") {
        const resp = await route.fetch();
        const body = await resp.json();
        body.features = { ...(body.features || {}), live_channels_enabled: true };
        body.llm_provider = "anthropic";
        body.llm_model = "claude-haiku-4-5";
        body.llm_api_key_set = true;
        body.llm_configured = true;
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
        return;
      }
      if (method === "PUT") {
        const patch = (route.request().postDataJSON() as Record<string, unknown>) || {};
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            ...patch,
            llm_provider: "anthropic",
            llm_model: "claude-haiku-4-5",
            llm_api_key_set: true,
            llm_configured: true,
          }),
        });
        return;
      }
      await route.continue();
    });
    await page.route("**/api/admin/live-channels/craft-options", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          motifs: [{ value: "action", label: "Action" }],
          filter_options: {
            genres: [{ value: "Action", label: "Action", count: 42 }],
            decades: [{ value: 1970, label: "1970s", count: 18 }],
            themes: [{ value: "martial arts", label: "martial arts", count: 12 }],
            content_ratings: [{ value: "PG", label: "PG", count: 25 }],
          },
        }),
      });
    });
    await page.route("**/api/admin/live-channels/status", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          enabled: true,
          ready: true,
          channel_count: 1,
          channels: [
            {
              id: "ch-104",
              number: 104,
              name: "Sample Action",
              source: "motif",
              media_scope: "movies",
              subtitles_enabled: true,
              llm_fill: Boolean(savedPatch?.llm_fill),
              craft_filters: { decade: 1970, themes: ["martial arts"] },
              now_playing: { title: "Sample Classic" },
              health: "ok",
              program_count: 10,
            },
          ],
        }),
      });
    });
    await page.route("**/api/admin/live-channels/channels/ch-104/settings", async (route) => {
      if (route.request().method() === "PATCH") {
        savedPatch = route.request().postDataJSON() as Record<string, unknown>;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            ok: true,
            channel_id: "ch-104",
            name: String(savedPatch.name || "Sample Action"),
            media_scope: String(savedPatch.media_scope || "movies"),
            subtitles_enabled: Boolean(savedPatch.subtitles_enabled),
            llm_fill: Boolean(savedPatch.llm_fill),
            message: "Station craft saved. Refill to apply the lineup.",
          }),
        });
        return;
      }
      await route.continue();
    });

    await page.goto("/admin/live-channels");
    await page.getByTestId("live-board-edit-ch-104").click();

    const card = page.getByTestId("live-channels-station-settings-card");
    await expect(card).toBeVisible();

    // No orphan duplicate "Motif" note above the toggle.
    await expect(page.getByTestId("live-channels-station-source-ch-104")).toHaveCount(0);

    // Curator LLM fill is a Settings Kit switch and is enabled when household LLM is configured.
    const llmSwitch = page.getByRole("switch", { name: /Shape with the Curator/i });
    await expect(llmSwitch).toBeEnabled();
    await expect(llmSwitch).not.toBeChecked();
    await expect(card).not.toContainText(/turn on a household LLM first/i);

    // Captions is also a Settings Kit switch.
    const captionsSwitch = page.getByRole("switch", { name: /Show captions when the channel has them/i });
    await expect(captionsSwitch).toBeChecked();

    // Filter controls in "Narrow the pool" do not overlap horizontally.
    const genreBox = await page.getByTestId("live-channels-station-genre-ch-104").boundingBox();
    const decadeBox = await page.getByTestId("live-channels-station-decade-ch-104").boundingBox();
    expect(genreBox).not.toBeNull();
    expect(decadeBox).not.toBeNull();
    if (genreBox && decadeBox) {
      const sameRow = Math.abs(genreBox.y - decadeBox.y) < 10;
      if (sameRow) {
        expect(decadeBox.x).toBeGreaterThanOrEqual(genreBox.x + genreBox.width - 1);
      }
    }

    // Bottom action buttons sit cleanly inside the card without clipping.
    const cardBox = await card.boundingBox();
    const saveBtn = page.getByTestId("live-channels-station-save-ch-104");
    const refillBtn = page.getByTestId("live-channels-station-refill-cta-ch-104");
    await expect(saveBtn).toBeVisible();
    await expect(refillBtn).toBeVisible();
    const saveBox = await saveBtn.boundingBox();
    const refillBox = await refillBtn.boundingBox();
    expect(cardBox && saveBox && refillBox).toBeTruthy();
    if (cardBox && saveBox && refillBox) {
      expect(saveBox.y + saveBox.height).toBeLessThanOrEqual(cardBox.y + cardBox.height + 1);
      expect(refillBox.y + refillBox.height).toBeLessThanOrEqual(cardBox.y + cardBox.height + 1);
    }

    // Toggle Curator LLM fill on cleanly and save.
    await page.getByTestId("live-channels-station-llm-fill-ch-104").locator("label").click();
    await expect(llmSwitch).toBeChecked();
    await expect(page.getByTestId("live-channels-station-llm-reopen-ch-104")).toBeVisible();

    // Number can be changed after creation; unchanged fields are not sent.
    await page.getByTestId("live-channels-station-number-ch-104").fill("120");

    await saveBtn.click();
    await expect.poll(() => savedPatch?.llm_fill).toBe(true);
    expect(savedPatch?.media_scope).toBe("movies");
    expect(savedPatch?.number).toBe(120);
    expect(savedPatch).not.toHaveProperty("collection_id");
  });

  test("Channel settings disables Curator LLM fill with helper copy when no household LLM is configured", async ({ page }) => {
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() === "GET") {
        const resp = await route.fetch();
        const body = await resp.json();
        body.features = { ...(body.features || {}), live_channels_enabled: true };
        body.llm_provider = "openai";
        body.llm_api_key = "";
        body.llm_api_key_set = false;
        body.llm_configured = false;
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
          channel_count: 1,
          channels: [
            {
              id: "ch-105",
              number: 105,
              name: "Sample Drama",
              source: "motif",
              media_scope: "movies",
              health: "ok",
              program_count: 6,
            },
          ],
        }),
      });
    });

    await page.goto("/admin/live-channels");
    await page.getByTestId("live-board-edit-ch-105").click();

    const llmSwitch = page.getByRole("switch", { name: /Shape with the Curator/i });
    await expect(llmSwitch).toBeDisabled();
    await expect(page.getByTestId("live-channels-station-llm-fill-ch-105")).toContainText(
      /Turn on a household LLM first/i,
    );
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
