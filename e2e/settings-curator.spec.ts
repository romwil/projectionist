import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

async function signInWithCurator(
  page: Page,
  opts: {
    role?: "member" | "owner";
    isYouth?: boolean;
    theme?: "lights_down" | "lights_up";
    initialCuratorId?: string | null;
  } = {},
) {
  const isYouth = Boolean(opts.isYouth);
  const role = opts.role ?? "member";
  const theme = opts.theme ?? "lights_down";
  const patches: Record<string, unknown>[] = [];
  let curatorId: string | null = opts.initialCuratorId ?? null;

  await page.addInitScript((storedTheme) => {
    localStorage.setItem("projectionist.ui_theme", storedTheme);
  }, theme);

  const buildUser = () => ({
    id: isYouth ? "youth-1" : `${role}-1`,
    display_name: isYouth ? "Youth Member" : role === "owner" ? "Owner" : "Member",
    preferred_name: "",
    role,
    is_youth: isYouth,
    ui_theme: theme,
    ui_font_size: "medium",
    curator_id: curatorId,
    default_persona_id: curatorId,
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
      if (isYouth && ("curator_id" in body || "default_persona_id" in body)) {
        await route.fulfill({
          status: 403,
          contentType: "application/json",
          body: JSON.stringify({
            detail: "Your curator is set by the household owner.",
          }),
        });
        return;
      }
      const next =
        (typeof body.curator_id === "string" && body.curator_id) ||
        (typeof body.default_persona_id === "string" && body.default_persona_id) ||
        null;
      if (next) {
        curatorId = next;
      }
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ user: buildUser(), authenticated: true }),
    });
  });

  await page.route("**/api/persona", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        curator_name: "Placeholder",
        persona_identity: "A patient guide",
      }),
    });
  });

  return { patches, getCuratorId: () => curatorId };
}

test.describe("Settings → Your curator", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("loads roster, switches curator with autosave toast, persists on reload, and reflects on Profile", async ({
    page,
  }) => {
    const { patches } = await signInWithCurator(page);
    await page.goto("/settings/curator");

    await expect(page.getByTestId("settings-curator")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Your curator" })).toBeVisible();
    await expect(page.getByTestId("settings-nav-curator")).toHaveClass(
      /settings-rail-link-active/,
    );
    await expect(page.getByRole("button", { name: /^save$/i })).toHaveCount(0);

    // Default active curator from real GET /api/curators roster.
    await expect(page.getByTestId("settings-curator-current-name")).toHaveText("The Steward");
    await expect(page.getByTestId("curator-option-classic-curator")).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    // Select a different curator -> autosaves via PATCH /api/auth/me with Saved toast.
    await page.getByTestId("curator-option-blunt-archivist").click();
    await expect(page.getByTestId("settings-saved-toast")).toContainText("Saved");
    expect(patches).toContainEqual({ curator_id: "blunt-archivist" });
    await expect(page.getByTestId("settings-curator-current-name")).toHaveText("The Ledger");
    await expect(page.getByTestId("curator-option-blunt-archivist")).toHaveAttribute(
      "aria-pressed",
      "true",
    );

    // Reload and verify the saved choice persisted.
    await page.reload();
    await expect(page.getByTestId("settings-curator-current-name")).toHaveText("The Ledger");
    await expect(page.getByTestId("curator-selected-blunt-archivist")).toBeVisible();

    // Navigate to Profile and confirm the chosen curator and link to /settings/curator.
    await page.goto("/settings/profile");
    await expect(page.getByTestId("settings-profile-curator")).toContainText("The Ledger");
    const changeLink = page.getByTestId("profile-curator-change");
    await expect(changeLink).toHaveAttribute("href", "/settings/curator");
    await changeLink.click();
    await expect(page).toHaveURL(/\/settings\/curator$/);
  });

  test("locks switching for Youth accounts with a calm owner-managed note", async ({ page }) => {
    const { patches } = await signInWithCurator(page, {
      isYouth: true,
      initialCuratorId: "enthusiastic-scout",
    });
    await page.goto("/settings/curator");

    await expect(page.getByTestId("settings-curator-youth-note")).toBeVisible();
    await expect(page.getByTestId("settings-curator-youth-note")).toContainText(
      "Chosen by the household owner",
    );
    await expect(page.getByTestId("settings-curator-current-name")).toHaveText("Spark");
    await expect(page.getByTestId("curator-option-classic-curator")).toBeDisabled();
    await expect(page.getByTestId("curator-option-enthusiastic-scout")).toBeDisabled();
    expect(patches).toHaveLength(0);
  });

  test("renders cleanly at 390px phone viewport without horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signInWithCurator(page, { initialCuratorId: "enthusiastic-scout" });
    await page.goto("/settings/curator");

    await expect(page.getByTestId("settings-curator")).toBeVisible();
    await expect(page.getByTestId("curator-option-enthusiastic-scout")).toBeVisible();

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
      await signInWithCurator(page, { theme: theme.pref, initialCuratorId: "blunt-archivist" });
      await page.goto("/settings/curator");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await expect(page.getByTestId("settings-curator-roster")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include('[data-testid="settings-curator"]')
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations, JSON.stringify(results.violations, null, 2)).toEqual([]);
    });
  }
});
