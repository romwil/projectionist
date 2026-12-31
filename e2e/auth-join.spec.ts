import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUnauthenticated,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const DEMO_CURATORS = [
  {
    id: "classic-curator",
    name: "Arthur",
    preset_name: "Classic Curator",
    tagline: "Warm, knowledgeable film-nerd who loves cinema history.",
    personality: "Warm, enthusiastic film historian.",
    voice: "Inviting, warm, and genuinely passionate about film.",
    sample_note:
      "If you only have ninety minutes, this one holds a single hallway better than most epics hold a continent.",
    youth_friendly: true,
    avatar: "A",
    avatar_key: "classic",
    accent_tone: "accent",
  },
  {
    id: "deadpan-critic",
    name: "Margo",
    preset_name: "Deadpan Critic",
    tagline: "Dry, sharp, understated wit with high taste standards.",
    personality: "Wry, deadpan film critic.",
    voice: "Dry, concise, subtly witty, never tries too hard.",
    sample_note:
      "Three acts, zero wasted dialogue, and a lead performance that refuses to ask for your approval.",
    youth_friendly: false,
    avatar: "M",
    avatar_key: "critic",
    accent_tone: "slate",
  },
  {
    id: "late-night-host",
    name: "Sloane",
    preset_name: "Late-Night Host",
    tagline: "Playful midnight-movie showman with cult-classic energy.",
    personality: "Charismatic midnight-movie programmer.",
    voice: "Playful, conspiratorial, cozy late-night energy.",
    sample_note:
      "Best watched past eleven with the lights all the way down and no intention of checking your phone.",
    youth_friendly: false,
    avatar: "S",
    avatar_key: "midnight",
    accent_tone: "rose",
  },
  {
    id: "enthusiastic-scout",
    name: "Spark",
    preset_name: "Enthusiastic Scout",
    tagline: "Upbeat adventure-seeker who celebrates hidden gems.",
    personality: "Energetic, optimistic explorer.",
    voice: "Bright, encouraging, curious, and family-friendly.",
    sample_note:
      "A big-hearted adventure with a soundtrack you will be humming on the walk to the kitchen.",
    youth_friendly: true,
    avatar: "K",
    avatar_key: "scout",
    accent_tone: "success",
  },
  {
    id: "minimalist-librarian",
    name: "Nora",
    preset_name: "Minimalist Librarian",
    tagline: "Calm, crisp, zero-fluff archivist of your shelf.",
    personality: "Calm, precise media archivist.",
    voice: "Brief, calm, factual, zero fluff.",
    sample_note: "1994. 102 min. Tightly edited procedural with a quiet, exact final scene.",
    youth_friendly: false,
    avatar: "N",
    avatar_key: "archivist",
    accent_tone: "warning",
  },
];

async function setTheme(page: Page, stored: "lights_down" | "lights_up") {
  await page.addInitScript((value) => {
    try {
      localStorage.setItem("projectionist.ui_theme", value);
    } catch {
      // storage blocked
    }
  }, stored);
}

async function mockCuratorsEndpoint(page: Page) {
  await page.route("**/api/curators*", async (route) => {
    const url = new URL(route.request().url());
    const youthOnly = url.searchParams.get("youth_only") === "true";
    const curators = youthOnly
      ? DEMO_CURATORS.filter((c) => c.youth_friendly)
      : DEMO_CURATORS;
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        curators,
        default_curator_id: "classic-curator",
        default_youth_curator_id: "enthusiastic-scout",
      }),
    });
  });
}

async function mockInviteValidation(
  page: Page,
  token: string,
  payload: Record<string, unknown>,
  invalidDetail = "Invite has expired.",
) {
  await page.route("**/api/invites/validate*", async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get("token") === token) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(payload),
      });
      return;
    }
    await route.fulfill({
      status: 400,
      contentType: "application/json",
      body: JSON.stringify({ detail: invalidDetail }),
    });
  });
}

async function expectNoSeriousAxeViolations(page: Page) {
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const blocking = results.violations
    .filter((v) => v.impact === "serious" || v.impact === "critical")
    .map((v) => ({
      id: v.id,
      impact: v.impact,
      help: v.help,
      targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")),
      summary: v.nodes[0]?.failureSummary,
    }));
  expect(blocking, JSON.stringify(blocking, null, 2)).toEqual([]);
}

test.describe("Join invite onboarding screen (11h)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockAuthUnauthenticated(page);
    await mockCuratorsEndpoint(page);
  });

  test("walks through desktop 3-step adult invite flow, picks a curator, and submits preferences", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setTheme(page, "lights_down");
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      oidc_enabled: true,
      auth_methods: ["plex", "oidc", "local"],
    });
    await mockInviteValidation(page, "demo-invite-adult", {
      valid: true,
      invite: {
        role: "member",
        is_youth: false,
        allowed_methods: ["plex", "oidc", "local"],
        inviter_display_name: "Jordan",
        expires_at: "2026-12-12T12:00:00Z",
        curator_id: null,
        curator: null,
        curator_locked: false,
        youth_max_rating: null,
      },
    });

    let capturedRedeemBody: Record<string, unknown> | null = null;
    await page.route("**/api/invites/redeem/local", async (route) => {
      capturedRedeemBody = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          user: {
            id: "u-alex",
            username: "alex.demo",
            display_name: "alex.demo",
            preferred_name: "Alex",
            role: "member",
            is_youth: false,
            default_persona_id: "deadpan-critic",
          },
          curator_id: "deadpan-critic",
        }),
      });
    });

    await page.goto("/join?token=demo-invite-adult");
    await expect(page.getByTestId("auth-join-page")).toBeVisible();

    // Two-column desktop layout: 640px left showcase, 520px right card.
    const brand = page.getByTestId("auth-join-brand");
    const card = page.getByTestId("auth-join-card");
    const brandBox = await brand.boundingBox();
    const cardBox = await card.boundingBox();
    expect(brandBox).not.toBeNull();
    expect(cardBox).not.toBeNull();
    expect(Math.round(brandBox!.width)).toBe(640);
    expect(Math.round(cardBox!.width)).toBe(520);
    expect(cardBox!.x).toBeGreaterThanOrEqual(brandBox!.x + brandBox!.width);

    // Lamp strike animation runs on projector illustration.
    const lampAnim = await brand
      .locator(".fx-lamp")
      .first()
      .evaluate((el) => getComputedStyle(el).animationName);
    expect(lampAnim).toContain("fx-strike");

    // Step 1: Inviter welcome, curator picker, and preferred name.
    await expect(page.getByTestId("join-step-1")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Jordan saved you a seat." })).toBeVisible();
    await expect(page.getByTestId("join-curator-welcome")).toBeVisible();

    const curatorGrid = page.getByTestId("join-curator-grid");
    await expect(curatorGrid.locator("[role='radio']")).toHaveCount(5);

    const criticCard = page.getByTestId("join-curator-deadpan-critic");
    await expect(criticCard).toBeVisible();
    await criticCard.click();
    await expect(criticCard).toHaveAttribute("aria-checked", "true");

    await page.getByTestId("join-preferred-name").fill("Alex");
    await page.getByTestId("join-step1-continue").click();

    // Step 2: Set up sign-in (shows chosen curator summary + methods).
    await expect(page.getByTestId("join-step-2")).toBeVisible();
    await expect(page.getByTestId("join-step2-summary")).toContainText("Margo");
    await expect(page.getByTestId("join-step2-summary")).toContainText("Alex");
    await expect(page.getByTestId("join-plex-btn")).toBeVisible();
    await expect(page.getByTestId("join-oidc-btn")).toBeVisible();

    await page.getByTestId("join-show-local").click();
    await page.getByTestId("join-username").fill("alex.demo");
    await page.getByTestId("join-password").fill("cinema-projector-2026");
    await page.getByTestId("join-local-submit").click();

    // Step 3: Ready / done state + verified redeem payload.
    await expect(page.getByTestId("join-step-3")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Welcome, Alex" })).toBeVisible();
    await expect(page.getByTestId("join-done-summary")).toContainText("Margo");
    await expect(page.getByTestId("join-finish-enter")).toBeVisible();
    expect(capturedRedeemBody).toEqual({
      token: "demo-invite-adult",
      username: "alex.demo",
      password: "cinema-projector-2026",
      preferred_name: "Alex",
      curator_id: "deadpan-critic",
    });
  });

  test("locks youth invites to a youth-friendly curator and displays rating ceiling via /invite/:token", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await setTheme(page, "lights_down");
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["local"],
    });
    await mockInviteValidation(page, "demo-invite-youth", {
      valid: true,
      invite: {
        role: "member",
        is_youth: true,
        allowed_methods: ["local"],
        inviter_display_name: "Jordan",
        expires_at: "2026-12-12T12:00:00Z",
        curator_id: "enthusiastic-scout",
        curator: DEMO_CURATORS[3],
        curator_locked: true,
        youth_max_rating: "PG-13",
      },
    });

    let capturedRedeemBody: Record<string, unknown> | null = null;
    await page.route("**/api/invites/redeem/local", async (route) => {
      capturedRedeemBody = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          user: {
            id: "u-river",
            username: "river.demo",
            display_name: "river.demo",
            preferred_name: "River",
            role: "member",
            is_youth: true,
            default_persona_id: "enthusiastic-scout",
          },
          curator_id: "enthusiastic-scout",
        }),
      });
    });

    // Legacy /invite/:token URL works seamlessly.
    await page.goto("/invite/demo-invite-youth");
    await expect(page.getByTestId("auth-join-page")).toBeVisible();
    await expect(page.getByTestId("join-youth-badge")).toContainText("PG-13");

    // Step 1 renders locked youth curator card, not the 5-card adult picker.
    await expect(page.getByTestId("join-youth-curator-card")).toBeVisible();
    await expect(page.getByTestId("join-youth-curator-card")).toContainText("Spark");
    await expect(page.getByTestId("join-youth-curator-card")).toContainText("PG-13");
    await expect(page.getByTestId("join-curator-grid")).toHaveCount(0);

    await page.getByTestId("join-preferred-name").fill("River");
    await page.getByTestId("join-step1-continue").click();

    // Local-only invite expands the local account form directly.
    await expect(page.getByTestId("join-local-form")).toBeVisible();
    await page.getByTestId("join-username").fill("river.demo");
    await page.getByTestId("join-password").fill("scout-adventure-2026");
    await page.getByTestId("join-local-submit").click();

    await expect(page.getByTestId("join-step-3")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Welcome, River" })).toBeVisible();
    // Client does not override locked youth curator; server enforces it.
    expect(capturedRedeemBody).toEqual({
      token: "demo-invite-youth",
      username: "river.demo",
      password: "scout-adventure-2026",
      preferred_name: "River",
    });
  });

  test("shows clear error states for invalid/expired and missing invite tokens", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockFeatures(page, { multi_user_enabled: true, auth_methods: ["plex", "local"] });
    await mockInviteValidation(
      page,
      "valid-only-token",
      { valid: true },
      "Invite has expired.",
    );

    await page.goto("/join?token=expired-demo-token");
    await expect(page.getByTestId("join-invalid-state")).toBeVisible();
    await expect(
      page.getByRole("heading", { level: 1, name: "This invite has expired" }),
    ).toBeVisible();
    const errEl = page.getByTestId("join-error");
    await expect(errEl).toHaveAttribute("role", "alert");
    await expect(errEl).toContainText("expired");
    await expect(page.getByTestId("join-back-to-login")).toHaveAttribute("href", "/login");

    await page.goto("/join");
    await expect(page.getByTestId("join-invalid-state")).toBeVisible();
    await expect(
      page.getByRole("heading", { level: 1, name: "Missing invite link" }),
    ).toBeVisible();
  });

  test("stacks cleanly on mobile (390x844) with zero horizontal overflow across steps", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });
    await mockInviteValidation(page, "demo-invite-mobile", {
      valid: true,
      invite: {
        role: "member",
        is_youth: false,
        allowed_methods: ["plex", "local"],
        expires_at: "2026-12-12T12:00:00Z",
        curator_id: null,
        curator: null,
        curator_locked: false,
        youth_max_rating: null,
      },
    });

    await page.goto("/join?token=demo-invite-mobile");
    await expect(page.getByTestId("join-step-1")).toBeVisible();

    const brandBox = await page.getByTestId("auth-join-brand").boundingBox();
    const cardBox = await page.getByTestId("auth-join-card").boundingBox();
    expect(brandBox).not.toBeNull();
    expect(cardBox).not.toBeNull();
    expect(cardBox!.y).toBeGreaterThanOrEqual(brandBox!.y + brandBox!.height);

    const overflowStep1 = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflowStep1, "horizontal overflow on step 1").toBe(false);

    await page.getByTestId("join-step1-continue").click();
    await expect(page.getByTestId("join-step-2")).toBeVisible();

    const overflowStep2 = await page.evaluate(
      () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
    );
    expect(overflowStep2, "horizontal overflow on step 2").toBe(false);
  });

  test("turns off projector lamp strike animation under prefers-reduced-motion", async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockFeatures(page, { multi_user_enabled: true, auth_methods: ["plex", "local"] });
    await mockInviteValidation(page, "demo-invite-motion", {
      valid: true,
      invite: {
        role: "member",
        is_youth: false,
        allowed_methods: ["plex", "local"],
        curator_locked: false,
      },
    });

    await page.goto("/join?token=demo-invite-motion");
    await expect(page.getByTestId("join-step-1")).toBeVisible();
    const lampAnim = await page
      .getByTestId("auth-join-brand")
      .locator(".fx-lamp")
      .first()
      .evaluate((el) => getComputedStyle(el).animationName);
    expect(lampAnim).toBe("none");
  });

  for (const theme of [
    { stored: "lights_down" as const, attr: "lights-down" },
    { stored: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`passes axe WCAG 2 A/AA in ${theme.attr} across adult curator picker, youth card, and sign-in step`, async ({
      page,
    }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      await setTheme(page, theme.stored);
      await mockFeatures(page, {
        multi_user_enabled: true,
        local_login_enabled: true,
        oidc_enabled: true,
        auth_methods: ["plex", "oidc", "local"],
      });
      await mockInviteValidation(page, "demo-invite-axe", {
        valid: true,
        invite: {
          role: "member",
          is_youth: false,
          allowed_methods: ["plex", "oidc", "local"],
          inviter_display_name: "Jordan",
          expires_at: "2026-12-12T12:00:00Z",
          curator_id: null,
          curator: null,
          curator_locked: false,
          youth_max_rating: null,
        },
      });

      await page.goto("/join?token=demo-invite-axe");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await expect(page.getByTestId("join-step-1")).toBeVisible();
      await expectNoSeriousAxeViolations(page);

      await page.getByTestId("join-step1-continue").click();
      await expect(page.getByTestId("join-step-2")).toBeVisible();
      await page.getByTestId("join-show-local").click();
      await expectNoSeriousAxeViolations(page);

      // Also audit Youth invite card in this theme.
      await page.unroute("**/api/invites/validate*");
      await mockInviteValidation(page, "demo-invite-youth-axe", {
        valid: true,
        invite: {
          role: "member",
          is_youth: true,
          allowed_methods: ["local"],
          inviter_display_name: "Jordan",
          expires_at: "2026-12-12T12:00:00Z",
          curator_id: "enthusiastic-scout",
          curator: DEMO_CURATORS[3],
          curator_locked: true,
          youth_max_rating: "PG-13",
        },
      });
      await page.goto("/join?token=demo-invite-youth-axe");
      await expect(page.getByTestId("join-youth-curator-card")).toBeVisible();
      await expectNoSeriousAxeViolations(page);
    });
  }

  test("an invite may name the inviter and curator, never library data", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockFeatures(page, {
      multi_user_enabled: true,
      local_login_enabled: true,
      auth_methods: ["plex", "local"],
    });
    await mockInviteValidation(page, "demo-invite-private", {
      valid: true,
      invite: {
        role: "member",
        is_youth: false,
        allowed_methods: ["plex", "local"],
        inviter_display_name: "Jordan",
        expires_at: "2026-12-12T12:00:00Z",
        curator_id: "classic-curator",
        curator: DEMO_CURATORS[0],
        curator_locked: false,
        youth_max_rating: null,
      },
    });

    await page.goto("/join?token=demo-invite-private");
    await expect(page.getByRole("heading", { level: 1, name: "Jordan saved you a seat." })).toBeVisible();
    await expect(page.getByTestId("join-curator-welcome")).toContainText("Arthur");
    const text = await page.getByTestId("auth-join-page").innerText();
    expect(text).not.toMatch(/\b\d+\s+(films|movies|shows|titles)\b/i);
    await expect(page.getByTestId("auth-join-page").locator("[data-testid*='poster']")).toHaveCount(0);
  });
});
