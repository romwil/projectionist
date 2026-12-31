import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

type PlaybackState = {
  subtitles_default: boolean;
  subtitle_language: string;
  subtitle_position: "bottom" | "top";
  subtitle_size: "small" | "medium" | "large";
  audio_language: string;
  autoplay_next: boolean;
  autoplay_countdown_s: 5 | 8 | 15;
  still_watching_after: number;
  default_quality: "auto" | "original" | "2160p" | "1080p" | "720p" | "480p";
};

async function signInWithPlayback(
  page: Page,
  opts: {
    role?: "member" | "owner";
    isYouth?: boolean;
    theme?: "lights_down" | "lights_up";
    initialPlayback?: Partial<PlaybackState>;
  } = {},
) {
  const isYouth = Boolean(opts.isYouth);
  const role = opts.role ?? "member";
  const theme = opts.theme ?? "lights_down";
  const patches: Record<string, unknown>[] = [];
  await page.addInitScript((storedTheme) => {
    localStorage.setItem("projectionist.ui_theme", storedTheme);
  }, theme);
  let playback: PlaybackState = {
    subtitles_default: false,
    subtitle_language: "en",
    subtitle_position: "bottom",
    subtitle_size: "medium",
    audio_language: "original",
    autoplay_next: !isYouth,
    autoplay_countdown_s: 8,
    still_watching_after: 3,
    default_quality: "auto",
    ...(opts.initialPlayback ?? {}),
  };

  const buildUser = () => ({
    id: isYouth ? "youth-1" : `${role}-1`,
    display_name: isYouth ? "Youth Member" : role === "owner" ? "Owner" : "Member",
    preferred_name: "",
    role,
    is_youth: isYouth,
    ui_theme: theme,
    ui_font_size: "medium",
    playback: { ...playback },
  });

  await mockFeatures(page, { multi_user_enabled: true });
  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: { multi_user_enabled: true, llm_configured: true },
        auth_methods: ["plex"],
        auth: { mode: "plex", plex_login_enabled: true },
        authenticated: true,
        user: buildUser(),
      }),
    });
  });

  await page.route("**/api/auth/me", async (route) => {
    if (route.request().method() === "PATCH") {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      patches.push(body);
      if (body.playback && typeof body.playback === "object") {
        playback = { ...playback, ...(body.playback as Partial<PlaybackState>) };
      }
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ user: buildUser(), authenticated: true }),
    });
  });

  return { patches, getPlayback: () => playback };
}

test.describe("You → Watching", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("loads defaults, saves changes via PATCH /api/auth/me, and persists across reload", async ({
    page,
  }) => {
    const { patches } = await signInWithPlayback(page);
    await page.goto("/settings/watching");

    await expect(page.getByTestId("settings-playback")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Watching", level: 1 })).toBeVisible();
    await expect(page.getByTestId("settings-nav-watching")).toHaveClass(/settings-rail-link-active/);
    await expect(page.getByTestId("settings-playback-owner-link")).toHaveCount(0);

    // Adult defaults.
    await expect(page.getByTestId("playback-subtitles-default")).not.toBeChecked();
    await expect(page.getByTestId("playback-autoplay-next")).toBeChecked();
    await expect(page.getByTestId("playback-autoplay-countdown-8")).toBeChecked();
    await expect(page.getByTestId("playback-subtitle-language")).toHaveValue("en");
    await expect(page.getByTestId("playback-subtitle-position-bottom")).toBeChecked();
    await expect(page.getByTestId("playback-subtitle-size-medium")).toBeChecked();
    await expect(page.getByTestId("playback-audio-language")).toHaveValue("original");
    await expect(page.getByTestId("playback-still-watching")).toHaveValue("3");
    await expect(page.getByTestId("playback-default-quality")).toHaveValue("auto");

    // Toggle subtitles on.
    await page.getByTestId("playback-subtitles-default").click();
    await expect(page.getByTestId("settings-saved-toast")).toContainText("Saved");
    expect(patches).toContainEqual({ playback: { subtitles_default: true } });

    // Change subtitle language, position, size, audio language, autoplay, countdown, still watching, quality.
    await page.getByTestId("playback-subtitle-language").selectOption("es");
    await page.getByTestId("playback-subtitle-position-top").click();
    await page.getByTestId("playback-subtitle-size-large").click();
    await page.getByTestId("playback-audio-language").selectOption("ja");
    await page.getByTestId("playback-autoplay-next").click();
    await page.getByText("15 s", { exact: true }).click();
    await page.getByTestId("playback-still-watching").selectOption("5");
    await page.getByTestId("playback-default-quality").selectOption("1080p");

    await expect
      .poll(() =>
        patches.some((p) => (p.playback as Record<string, unknown> | undefined)?.default_quality === "1080p"),
      )
      .toBe(true);

    // Reload and verify every saved preference persisted.
    await page.reload();
    await expect(page.getByTestId("playback-subtitles-default")).toBeChecked();
    await expect(page.getByTestId("playback-subtitle-language")).toHaveValue("es");
    await expect(page.getByTestId("playback-subtitle-position-top")).toBeChecked();
    await expect(page.getByTestId("playback-subtitle-size-large")).toBeChecked();
    await expect(page.getByTestId("playback-audio-language")).toHaveValue("ja");
    await expect(page.getByTestId("playback-autoplay-next")).not.toBeChecked();
    await expect(page.getByTestId("playback-autoplay-countdown-15")).toBeChecked();
    await expect(page.getByTestId("playback-still-watching")).toHaveValue("5");
    await expect(page.getByTestId("playback-default-quality")).toHaveValue("1080p");
  });

  test("defaults autoplay next to off for Youth accounts and shows owner link for owners", async ({
    page,
  }) => {
    await signInWithPlayback(page, { isYouth: true });
    await page.goto("/settings/watching");

    await expect(page.getByTestId("playback-autoplay-next")).not.toBeChecked();
    await expect(page.getByTestId("playback-autoplay-next-row")).toContainText(
      "Off by default for Youth accounts",
    );

    // Owner sees shortcut to Admin -> Playback.
    await signInWithPlayback(page, { role: "owner" });
    await page.goto("/settings/watching");
    await expect(page.getByTestId("settings-playback-owner-link")).toBeVisible();
  });

  test("renders cleanly at 390px phone viewport without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signInWithPlayback(page);
    await page.goto("/settings/watching");

    await expect(page.getByTestId("settings-playback")).toBeVisible();
    await expect(page.getByTestId("playback-default-quality")).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);
  });

  for (const theme of [
    { pref: "lights_down" as const, attr: "lights-down" },
    { pref: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`passes axe-core accessibility audit in ${theme.pref}`, async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
      await signInWithPlayback(page, { theme: theme.pref });
      await page.goto("/settings/watching");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await expect(page.getByTestId("settings-playback-watching-card")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include('[data-testid="settings-playback"]')
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
    });
  }
});
