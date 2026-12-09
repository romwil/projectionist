import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

const EXPECTED_SECTIONS = [
  { id: "getting-started", heading: "Getting started" },
  { id: "keyboard-shortcuts", heading: "Keyboard shortcuts" },
  { id: "watching-together", heading: "Watching together" },
  { id: "live-channels", heading: "Live channels" },
  { id: "your-curator", heading: "Your curator" },
  { id: "privacy-and-your-data", heading: "Privacy & your data" },
  { id: "about", heading: "About Projectionist" },
] as const;

async function setupSignedInSession(
  page: Page,
  opts: { theme?: "lights_down" | "lights_up"; version?: string } = {},
) {
  const theme = opts.theme ?? "lights_down";
  const version = opts.version ?? "1.49.0";

  await page.addInitScript(
    ({ storedTheme }) => {
      localStorage.setItem("projectionist.ui_theme", storedTheme);
    },
    { storedTheme: theme },
  );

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
        user: {
          id: "member-1",
          display_name: "Member",
          role: "member",
          is_youth: false,
          ui_theme: theme,
          ui_font_size: "medium",
        },
      }),
    });
  });

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        user: {
          id: "member-1",
          display_name: "Member",
          role: "member",
          is_youth: false,
          ui_theme: theme,
          ui_font_size: "medium",
        },
      }),
    });
  });

  await page.route("**/api/health", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "ok", version }),
    });
  });
}

async function assertNoHorizontalOverflow(page: Page) {
  const overflow = await page.evaluate(() => {
    const doc = document.documentElement;
    return {
      scrollWidth: doc.scrollWidth,
      clientWidth: doc.clientWidth,
    };
  });
  expect(
    overflow.scrollWidth,
    `Horizontal overflow: scrollWidth=${overflow.scrollWidth} > clientWidth=${overflow.clientWidth}`,
  ).toBeLessThanOrEqual(overflow.clientWidth);
}

async function assertAxeClean(page: Page) {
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

test.describe("Help & shortcuts (/help) + global ? dialog", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("renders all 7 sections, TOC anchor navigation, <kbd> shortcuts table, and About version/licence", async ({
    page,
  }) => {
    await setupSignedInSession(page, { version: "1.49.0-test" });
    await page.goto("/help");

    await expect(page.getByTestId("help-page")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: "Help & shortcuts" })).toBeVisible();

    // All 7 sections present with headings
    for (const sec of EXPECTED_SECTIONS) {
      await expect(page.getByTestId(`help-section-${sec.id}`)).toBeVisible();
      await expect(page.getByRole("heading", { level: 2, name: sec.heading })).toBeVisible();
      await expect(page.getByTestId(`help-toc-${sec.id}`)).toBeVisible();
    }

    // Sidebar anchor navigation updates URL hash and active TOC link
    await page.getByTestId("help-toc-keyboard-shortcuts").click();
    await expect(page).toHaveURL(/\/help#keyboard-shortcuts$/);
    await expect(page.getByTestId("help-toc-keyboard-shortcuts")).toHaveAttribute(
      "aria-current",
      "location",
    );

    // Shortcuts table renders <kbd> entries for Watching, Navigation, and Live
    const watchingGroup = page.getByTestId("help-shortcuts-watching");
    await expect(watchingGroup).toBeVisible();
    await expect(watchingGroup.locator("kbd", { hasText: "Space" })).toBeVisible();
    await expect(watchingGroup.locator("kbd", { hasText: "Hold Shift" })).toBeVisible();
    await expect(watchingGroup).toContainText("Back 10 seconds");
    await expect(watchingGroup).toContainText("Back or forward 30 seconds");

    await expect(page.getByTestId("help-shortcuts-global").locator("kbd", { hasText: /^\?$/ })).toBeVisible();
    await expect(page.getByTestId("help-shortcuts-live").locator("kbd", { hasText: /^G$/ })).toBeVisible();

    // About section and sidebar meta show running server version + AGPL-3.0 licence
    await expect(page.getByTestId("help-meta-version")).toContainText("Projectionist 1.49.0-test");
    await expect(page.getByTestId("help-meta")).toContainText("AGPL-3.0");
    await expect(page.getByTestId("help-about-version")).toContainText("Projectionist 1.49.0-test");
    await expect(page.getByTestId("help-about-license")).toContainText("AGPL-3.0");

    // Zero horizontal overflow at desktop 1440×900
    await assertNoHorizontalOverflow(page);
  });

  test("pressing ? on Explore opens the global shortcuts dialog, ignores typing inside inputs, and Esc closes + restores focus", async ({
    page,
  }) => {
    await setupSignedInSession(page);
    await page.goto("/explore");
    await expect(page.locator("#main")).toBeVisible();

    // Focus a non-editable control so we can verify focus restoration on Esc
    const askLink = page.getByRole("link", { name: /Ask the curator/i }).first();
    await askLink.focus();
    await expect(askLink).toBeFocused();

    // Press `?` on Explore -> global shortcuts dialog opens
    await page.keyboard.press("?");
    const dialog = page.getByTestId("keyboard-help-modal");
    await expect(dialog).toBeVisible();
    await expect(page.getByTestId("keyboard-help-player")).toContainText("Hold Shift");
    await expect(page.getByTestId("keyboard-help-global")).toContainText("Show this keyboard shortcuts list");
    await expect(page.getByTestId("keyboard-help-live")).toContainText("Open the guide while watching live");

    // Esc closes cleanly and restores focus
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(askLink).toBeFocused();

    // Pressing `?` inside a search input must NOT open the shortcuts dialog
    await page.goto("/search");
    const searchInput = page.getByRole("searchbox").first();
    await expect(searchInput).toBeVisible();
    await searchInput.click();
    await searchInput.type("why?");
    await expect(searchInput).toHaveValue("why?");
    await expect(page.getByTestId("keyboard-help-modal")).toBeHidden();
  });

  test("zero horizontal overflow at 390×844 phone viewport", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupSignedInSession(page);
    await page.goto("/help");

    await expect(page.getByTestId("help-page")).toBeVisible();
    await expect(page.getByTestId("help-section-keyboard-shortcuts")).toBeVisible();
    await assertNoHorizontalOverflow(page);

    // Also open the shortcuts dialog on phone and check overflow
    await page.getByTestId("help-open-shortcuts-dialog").click();
    await expect(page.getByTestId("keyboard-help-modal")).toBeVisible();
    await assertNoHorizontalOverflow(page);
  });

  for (const theme of [
    { stored: "lights_down" as const, attr: "lights-down" },
    { stored: "lights_up" as const, attr: "lights-up" },
  ]) {
    test(`axe-core WCAG 2 A/AA clean on /help and ? dialog in ${theme.stored}`, async ({ page }) => {
      await setupSignedInSession(page, { theme: theme.stored });
      await page.goto("/help");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await expect(page.getByTestId("help-content")).toBeVisible();
      await assertAxeClean(page);

      // Audit the open global ? shortcuts dialog as well
      await page.getByTestId("help-open-shortcuts-dialog").click();
      await expect(page.getByTestId("keyboard-help-modal")).toBeVisible();
      await assertAxeClean(page);
    });
  }
});
