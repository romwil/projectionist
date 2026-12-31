import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// First-run owner setup wizard (11h, design/boards/auth/setup-libraries.html,
// design/specs/auth.md §4) plus the six-step first hour (brief 53).
// All names, server URLs, paths, and counts below are placeholders.

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

const OWNER = { id: "owner-1", display_name: "Alex", role: "owner" };
const MEMBER = { id: "member-1", display_name: "Sam", role: "member" };

const PLACEHOLDER_SECTIONS = {
  server_name: "Home Media Server",
  sections: [
    { key: "1", title: "Movies", type: "movie", count: 2860, path: "/data/movies" },
    { key: "2", title: "TV Shows", type: "show", count: 312, path: "/data/tv" },
    { key: "3", title: "Kids", type: "movie", count: 410, path: "/data/kids" },
    { key: "4", title: "Home videos", type: "video", count: 88, path: "/data/home" },
  ],
};

function makeSetupState(overrides: Record<string, any> = {}) {
  const plexConnected = overrides.plexConnected ?? false;
  const skipped: string[] = overrides.skipped ?? [];
  const selected = overrides.selected ?? [];
  const inviteComplete = overrides.inviteComplete ?? false;
  const completed = overrides.completed ?? false;
  const dismissed = overrides.dismissed ?? false;
  const step =
    overrides.step ??
    (completed
      ? "done"
      : !plexConnected
        ? "plex"
        : !selected.length && !skipped.includes("libraries")
          ? "libraries"
          : !inviteComplete && !skipped.includes("invite")
            ? "invite"
            : "done");
  return {
    step,
    skipped,
    completed,
    dismissed,
    reminder: !dismissed && (!completed || skipped.length > 0),
    already_configured: false,
    steps: {
      plex: {
        complete: plexConnected,
        required: true,
        skipped: false,
        connected: plexConnected,
        verified: plexConnected,
        server_url: plexConnected ? "http://plex.local:32400" : "",
      },
      libraries: {
        complete: selected.length > 0,
        required: false,
        skipped: skipped.includes("libraries"),
        movie_section: selected.find((s: any) => s.role === "movies")?.title || "",
        tv_section: selected.find((s: any) => s.role === "tv")?.title || "",
        kids_section: selected.find((s: any) => s.role === "kids")?.title || "",
        selected,
      },
      curator: {
        complete: Boolean(overrides.curatorName),
        required: false,
        skipped: false,
        llm_configured: false,
        llm_provider: "",
        curator_name: overrides.curatorName || "",
      },
      invite: {
        complete: inviteComplete,
        required: false,
        skipped: skipped.includes("invite"),
        member_count: 1,
        invite_count: overrides.inviteCount ?? 0,
      },
      extras: {
        tmdb_configured: Boolean(overrides.tmdbConfigured),
        radarr_configured: false,
        sonarr_configured: false,
      },
    },
  };
}

async function applyTheme(page: Page, theme: "lights-down" | "lights-up") {
  await page.evaluate(async (next) => {
    document.documentElement.dataset.theme = next;
    // Wait for finite CSS transitions (0.15s button color transition in 01-tokens.css)
    // without waiting on infinite decorative animations (like the BrandLamp sputter).
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const finite = document
      .getAnimations()
      .filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity);
    await Promise.all(finite.map((a) => a.finished.catch(() => undefined)));
  }, theme);
}

test.describe("First-run owner setup (11h)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("walks Plex, libraries, curator, household, then Lights down and saves choices", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    await mockFeatures(page, {
      multi_user_enabled: true,
      setup_state: "active",
      setup_reminder: true,
    });
    await mockAuthUser(page, OWNER as never);

    let currentState = makeSetupState({ plexConnected: false });
    const postedSteps: Array<{ url: string; body: Record<string, any> }> = [];

    await page.route("**/api/plex/sections", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(PLACEHOLDER_SECTIONS),
      });
    });

    await page.route("**/api/setup/test/plex", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true, message: "Connected to Plex." }),
      });
    });

    await page.route("**/api/setup/**", async (route) => {
      const req = route.request();
      const url = req.url();
      if (url.includes("/api/setup/status") || url.includes("/api/setup/test/")) {
        return route.fallback();
      }
      if (req.method() === "POST") {
        const body = req.postDataJSON() || {};
        postedSteps.push({ url, body });
        if (url.endsWith("/api/setup/plex")) {
          currentState = makeSetupState({ plexConnected: true });
        } else if (url.endsWith("/api/setup/libraries")) {
          currentState = makeSetupState({
            plexConnected: true,
            selected: body.selected_libraries || [],
          });
        } else if (url.endsWith("/api/setup/invite")) {
          currentState = makeSetupState({
            plexConnected: true,
            selected: currentState.steps.libraries.selected,
            inviteComplete: true,
            curatorName: currentState.steps.curator.curator_name || body.curator_name || "",
          });
        } else if (url.endsWith("/api/setup/done")) {
          currentState = makeSetupState({
            plexConnected: true,
            selected: currentState.steps.libraries.selected,
            inviteComplete: true,
            curatorName: currentState.steps.curator.curator_name,
            completed: true,
          });
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(currentState),
        });
        return;
      }
      return route.fallback();
    });

    await page.route("**/api/setup", async (route) => {
      const req = route.request();
      if (req.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(currentState),
        });
        return;
      }
      const body = req.postDataJSON() || {};
      postedSteps.push({ url: req.url(), body });
      if (body.curator_name) {
        currentState = makeSetupState({
          plexConnected: true,
          selected: currentState.steps.libraries.selected,
          curatorName: body.curator_name,
        });
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(currentState),
      });
    });

    await page.route("**/api/library/quick-pick", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ item: null, why: "" }),
      });
    });
    await page.route("**/api/persona/presets", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "classic-curator",
            welcome_greeting: "Hi — I'm {curator_name}. What should we dig into today?",
          },
        ]),
      });
    });
    await page.route("**/api/persona", async (route) => {
      if (route.request().method() === "PUT") {
        await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
        return;
      }
      return route.fallback();
    });

    await page.goto("/setup");

    // Plex server (required, no skip). Unlock and You already happened.
    await expect(page.getByTestId("setup-step-plex")).toBeVisible();
    await expect(page.getByTestId("setup-flow-bar")).toBeVisible();
    await expect(page.getByTestId("setup-step-eyebrow")).toHaveText("Step 3 of 6");
    await expect(page.getByTestId("setup-skip")).toHaveCount(0);

    await page.getByTestId("setup-plex-url").fill("http://plex.local:32400");
    await page.getByTestId("setup-plex-token").fill("placeholder-plex-token");
    await page.getByTestId("setup-plex-test").click();
    await expect(page.getByTestId("setup-plex-test-result")).toContainText("Connected to Plex");
    await page.getByTestId("setup-continue").click();

    // Step 2: Choose libraries (board frame)
    await expect(page.getByTestId("setup-step-libraries")).toBeVisible();
    await expect(page.getByTestId("setup-step-eyebrow")).toHaveText("Step 4 of 6");
    await expect(page.getByTestId("setup-lib-1")).toContainText("Movies");
    await expect(page.getByTestId("setup-lib-1")).toContainText("2,860 titles");
    await expect(page.getByTestId("setup-lib-youth-3")).toHaveText("Youth too");
    await expect(page.getByTestId("setup-lib-toggle-4")).toHaveAttribute("aria-checked", "false");

    // Toggle Home videos on and save
    await page.getByTestId("setup-lib-toggle-4").click();
    await expect(page.getByTestId("setup-lib-toggle-4")).toHaveAttribute("aria-checked", "true");
    await page.getByTestId("setup-lib-role-4").selectOption("movies");
    await page.getByTestId("setup-continue").click();

    // Verify libraries POST payload
    const libPost = postedSteps.find((entry) => entry.url.endsWith("/api/setup/libraries"));
    expect(libPost).toBeTruthy();
    expect(libPost?.body.selected_libraries).toHaveLength(4);
    expect(libPost?.body.movie_section).toBe("Movies");
    expect(libPost?.body.tv_section).toBe("TV Shows");
    expect(libPost?.body.kids_section).toBe("Kids");

    await expect(page.getByTestId("setup-step-curator")).toBeVisible();
    await page.getByTestId("setup-curator-name").fill("Nora");
    await page.getByTestId("setup-voice-warm").click();
    await expect(page.getByTestId("setup-curator-line")).toContainText("Nora");
    await page.getByTestId("setup-continue").click();

    await expect(page.getByTestId("setup-step-invite")).toBeVisible();
    await page.getByTestId("setup-continue").click();

    await expect(page.getByTestId("setup-step-done")).toBeVisible();
    await expect(page.getByTestId("setup-step-eyebrow")).toHaveText("Lights down.");
    await page.getByTestId("setup-finish").click();
    await expect(page).toHaveURL(/\/explore/);
  });

  test("skip sets skipped badge; owner sees no top-bar reminder; the bell stays quiet", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    await mockFeatures(page, {
      multi_user_enabled: true,
      setup_state: "active",
      setup_reminder: true,
    });
    await mockAuthUser(page, OWNER as never);

    let currentState = makeSetupState({ plexConnected: true, step: "libraries" });

    await page.route("**/api/plex/sections", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(PLACEHOLDER_SECTIONS),
      });
    });

    await page.route("**/api/setup/**", async (route) => {
      const req = route.request();
      if (req.url().includes("/api/setup/status")) return route.fallback();
      if (req.method() === "POST" && req.url().endsWith("/api/setup/libraries")) {
        const body = req.postDataJSON() || {};
        expect(body.skip).toBe(true);
        currentState = makeSetupState({ plexConnected: true, skipped: ["libraries"] });
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(currentState),
        });
        return;
      }
      return route.fallback();
    });

    await page.route("**/api/setup", async (route) => {
      const req = route.request();
      if (req.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(currentState),
        });
        return;
      }
      if (req.method() === "POST") {
        currentState = makeSetupState({
          plexConnected: true,
          skipped: ["libraries"],
        });
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(currentState),
        });
        return;
      }
      return route.fallback();
    });

    // Skip libraries step on /setup
    await page.goto("/setup");
    await expect(page.getByTestId("setup-step-libraries")).toBeVisible();
    await page.getByTestId("setup-skip").click();
    await expect(page.getByTestId("setup-rail-libraries")).toContainText("Skipped");
    await expect(page.getByTestId("setup-step-curator")).toBeVisible();

    await page.goto("/explore");
    await expect(page.getByTestId("setup-reminder-banner")).toHaveCount(0);
    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-setup-reminder")).toHaveCount(0);
  });

  test("non-owner member is redirected away from /setup and never sees a setup reminder", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    await mockFeatures(page, {
      multi_user_enabled: true,
      setup_state: "active",
      setup_reminder: false,
    });
    await mockAuthUser(page, MEMBER as never);

    await page.goto("/setup");
    await expect(page).toHaveURL(/\/explore/);
    await expect(page.getByTestId("setup-reminder-banner")).toHaveCount(0);
  });

  test("390px phone viewport has no horizontal overflow and passes axe-core in Lights Down & Lights Up", async ({
    page,
  }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      setup_state: "active",
      setup_reminder: true,
    });
    await mockAuthUser(page, OWNER as never);

    const state = makeSetupState({ plexConnected: true, step: "libraries" });
    await page.route("**/api/setup", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(state),
      });
    });
    await page.route("**/api/plex/sections", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(PLACEHOLDER_SECTIONS),
      });
    });

    // Desktop Lights Down + Lights Up axe checks on /setup (Libraries board frame)
    await page.setViewportSize(DESKTOP);
    await page.goto("/setup");
    await expect(page.getByTestId("setup-step-libraries")).toBeVisible();

    for (const theme of ["lights-down", "lights-up"] as const) {
      await applyTheme(page, theme);
      const audit = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(audit.violations, `axe violations on /setup (${theme})`).toEqual([]);
    }

    // 390px phone viewport check
    await page.setViewportSize(PHONE);
    await expect(page.getByTestId("setup-step-libraries")).toBeVisible();
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);

    const phoneAudit = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(phoneAudit.violations, "axe violations on /setup (390px phone)").toEqual([]);
  });
});
