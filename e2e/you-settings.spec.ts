import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

async function signIn(page: Page) {
  const patches: Record<string, unknown>[] = [];
  let user: Record<string, unknown> = {
    id: "member-1",
    display_name: "Member",
    preferred_name: "",
    role: "member",
    ui_theme: "lights_down",
    ui_font_size: "medium",
    default_page: "auto",
    playback: {
      subtitles_default: false,
      subtitle_language: "en",
      subtitle_position: "bottom",
      subtitle_size: "medium",
      subtitle_color: "white",
      subtitle_background: "box",
      audio_language: "original",
      autoplay_next: true,
      autoplay_countdown_s: 8,
      still_watching_after: 3,
      default_quality: "auto",
    },
    newsletter_opt_in: false,
    nudge_opt_in: false,
    year_in_review_opt_in: false,
  };
  await mockFeatures(page, { multi_user_enabled: true });
  await mockCuratorApis(page);
  await page.route("**/api/auth/me", async (route) => {
    if (route.request().method() === "PATCH") {
      const patch = route.request().postDataJSON() as Record<string, unknown>;
      patches.push(patch);
      user = { ...user, ...patch };
      if (patch.playback && typeof patch.playback === "object") {
        user.playback = { ...(user.playback as object), ...(patch.playback as object) };
      }
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ user, authenticated: true }),
    });
  });
  await page.route("**/api/me/notification-prefs", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ prefs: {}, locked: {}, channels: {} }),
    });
  });
  return { patches };
}

test.describe("You pages", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("opens every You page and saves one Watching choice", async ({ page }) => {
    const { patches } = await signIn(page);
    for (const path of [
      "/settings/profile",
      "/settings/watching",
      "/settings/curator",
      "/settings/letters",
      "/settings/devices",
      "/settings/privacy",
    ]) {
      await page.goto(path);
      await expect(page.getByTestId("settings-layout")).toBeVisible();
    }
    await page.goto("/settings/watching");
    await expect(page.getByTestId("sync-chime-toggle")).toBeVisible();
    await page.getByTestId("playback-subtitles-default").click();
    await expect(page.getByTestId("settings-saved-toast")).toContainText("Saved");
    expect(patches.some((patch) => (patch.playback as { subtitles_default?: boolean })?.subtitles_default === true)).toBe(
      true,
    );
  });
});
