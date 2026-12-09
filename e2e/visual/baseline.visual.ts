// freeze must load before the mocks: they read Date.now() when they load.
import { FROZEN_TIMEZONE, freezePage, resetViewport } from "./freeze";
import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockAuthUnauthenticated,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "../fixtures/api-mocks";
import { completeOnboardingViaApi } from "../fixtures/helpers";
import { pinMovingServerRoutes } from "./server-fixtures";
import { SCREENS, THEMES, type Screen } from "./screens";

/** Tallest capture, in viewport heights. */
const MAX_CAPTURE_SCREENS = 2;

test.use({ timezoneId: FROZEN_TIMEZONE, locale: "en-US" });

async function mockOwner(page: Page, uiTheme: string) {
  await page.route("**/api/auth/me", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        user: {
          id: "bootstrap-owner",
          display_name: "Owner",
          role: "owner",
          ui_theme: uiTheme,
          ui_font_size: "medium",
        },
      }),
    });
  });
}

async function settle(page: Page, screen: Screen) {
  if (screen.loadingText) {
    await expect(page.getByText(screen.loadingText)).toHaveCount(0, { timeout: 15_000 });
  }
  await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => {});
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  await resetViewport(page);
}

// The e2e server starts with a fresh database, so Admin would show the first-run
// wizard instead of its sections. Finish onboarding the way the other e2e specs do.
test.beforeAll(async ({ request }) => {
  await completeOnboardingViaApi(request);
});

for (const theme of THEMES) {
  test.describe(theme.id, () => {
    test.use({ colorScheme: theme.colorScheme });

    for (const screen of SCREENS) {
      test(screen.name, async ({ page }) => {
        await prepare(page, screen, theme.pref);
        await page.goto(screen.path);
        await settle(page, screen);
        const viewport = page.viewportSize() ?? { width: 1440, height: 900 };
        await expect(page).toHaveScreenshot([theme.id, `${screen.name}.png`], {
          fullPage: true,
          // Long pages (Help runs to 40,000px) are capped at two screens. The top of a page
          // shows its chrome and type; the cap keeps the baseline small and the height stable.
          clip: { x: 0, y: 0, width: viewport.width, height: viewport.height * MAX_CAPTURE_SCREENS },
          animations: "disabled",
          caret: "hide",
        });
      });
    }
  });
}

async function prepare(page: Page, screen: Screen, uiTheme: string) {
  resetMockCertifications();
  await freezePage(page);
  await page.addInitScript(
    ({ pref }: { pref: string }) => {
      try {
        localStorage.setItem("projectionist.ui_theme", pref);
      } catch {
        // storage blocked: the mocks still carry the theme
      }
    },
    { pref: uiTheme },
  );
  await mockCuratorApis(page);
  await pinMovingServerRoutes(page);
  if (screen.signedOut) {
    await mockFeatures(page, { multi_user_enabled: true, local_login_enabled: true });
    await mockAuthUnauthenticated(page);
    return;
  }
  await mockFeatures(page, {
    live_channels_enabled: true,
    live_channels_ready: true,
    // The same profile /api/auth/me returns.
    user: {
      id: "bootstrap-owner",
      display_name: "Owner",
      role: "owner",
      ui_theme: uiTheme,
      ui_font_size: "medium",
    },
  });
  await mockLiveChannelsHousehold(page);
  await mockOwner(page, uiTheme);
}
