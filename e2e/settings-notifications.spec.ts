import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

// Settings → Notifications (design/specs/settings-admin.md, design/boards/settings-admin/settings-notifications):
// per-member 6x3 notification matrix with locked security channels, autosave + "Saved" toast,
// weekly letter preview, test push action, responsive phone layout, and axe-core in both themes.

type PrefRow = { app: boolean; email: boolean; push: boolean };
type PrefsMap = Record<string, PrefRow>;

function defaultPrefs(): PrefsMap {
  return {
    curator_note: { app: true, email: false, push: true },
    weekly_letter: { app: false, email: true, push: false },
    arrival: { app: true, email: true, push: true },
    new_in_collection: { app: true, email: false, push: false },
    household_message: { app: true, email: true, push: true },
    security: { app: true, email: true, push: false },
  };
}

async function setupMemberSession(
  page: Page,
  {
    theme = "lights_down",
    pushResponse = {
      ok: true,
      status: "sent",
      notified: 1,
      detail: "Test push sent.",
    },
    letterResponse = {
      empty: false,
      layout: "weekly_letter",
      label: "Weekly letter",
      subject: "Sunday morning from your curator",
      preheader: "Three placeholder picks for the week ahead.",
      html: "<!doctype html><html><body><h1>Sunday picks</h1><p>Placeholder note.</p></body></html>",
      text: "Sunday picks\n\nPlaceholder note.",
    },
  }: {
    theme?: "lights_down" | "lights_up";
    pushResponse?: Record<string, unknown>;
    letterResponse?: Record<string, unknown>;
  } = {},
) {
  let prefs = defaultPrefs();
  const puts: PrefsMap[] = [];
  const patches: Record<string, unknown>[] = [];
  let user: Record<string, unknown> = {
    id: "member-1",
    display_name: "Member",
    preferred_name: "",
    email: "member@example.com",
    notification_email: "member@example.com",
    role: "member",
    ui_theme: theme,
    ui_font_size: "medium",
    year_in_review_opt_in: false,
  };

  await mockFeatures(page, { multi_user_enabled: true });

  await page.route("**/api/auth/me", async (route) => {
    if (route.request().method() === "PATCH") {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      patches.push(body);
      user = { ...user, ...body };
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ user }),
    });
  });

  await page.route("**/api/me/notification-prefs", async (route) => {
    if (route.request().method() === "PUT") {
      const payload = route.request().postDataJSON() as { prefs?: PrefsMap };
      const incoming = payload?.prefs || {};
      puts.push(incoming);
      for (const [kind, channels] of Object.entries(incoming)) {
        if (prefs[kind]) {
          prefs[kind] = { ...prefs[kind], ...channels };
        }
      }
      prefs.security.app = true;
      prefs.security.email = true;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        prefs,
        locked: { security: ["app", "email"] },
        channels: { email_configured: true, push_configured: pushResponse.status === "sent" },
      }),
    });
  });

  await page.route("**/api/me/test-push", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(pushResponse),
    });
  });

  await page.route("**/api/me/weekly-letter/preview", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(letterResponse),
    });
  });

  return { puts, patches };
}

test.describe("You → Letters & alerts", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("renders the 6x3 board matrix, locks security app+email, and persists toggles via PUT", async ({
    page,
  }) => {
    const { puts } = await setupMemberSession(page);
    await page.goto("/settings/letters");

    await expect(page.getByTestId("settings-notifications-header")).toContainText(
      "Where each kind of update reaches you. The bell always keeps a copy. Locked rows stay on because those notices keep the household safe.",
    );
    await expect(page.getByTestId("notifications-push-where")).toContainText("Get these on this device?");
    await expect(page.getByTestId("notifications-cell-arrival-push")).toBeVisible();
    await expect(page.getByRole("button", { name: /save preferences/i })).toHaveCount(0);

    // Locked security cells stay checked and disabled.
    const secApp = page.getByTestId("notifications-cell-security-app");
    const secEmail = page.getByTestId("notifications-cell-security-email");
    const secPush = page.getByTestId("notifications-cell-security-push");
    await expect(secApp).toBeDisabled();
    await expect(secApp).toHaveAttribute("aria-checked", "true");
    await expect(secEmail).toBeDisabled();
    await expect(secEmail).toHaveAttribute("aria-checked", "true");
    await expect(secPush).toBeEnabled();
    await expect(secPush).toHaveAttribute("aria-checked", "false");

    // Toggle curator_note email on -> saves immediately and shows toast.
    const noteEmail = page.getByTestId("notifications-cell-curator_note-email");
    await expect(noteEmail).toHaveAttribute("aria-checked", "false");
    await noteEmail.click();
    await expect(noteEmail).toHaveAttribute("aria-checked", "true");
    await expect(page.getByTestId("settings-saved-toast")).toContainText("Saved");
    expect(puts.length).toBe(1);
    expect(puts[0].curator_note?.email).toBe(true);

    // Reloading reads persisted server state back.
    await page.reload();
    await expect(page.getByTestId("notifications-cell-curator_note-email")).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  test("Year in Review says it is in the Inbox already and the switch is for email", async ({ page }) => {
    const { patches } = await setupMemberSession(page);
    await page.goto("/settings/letters");

    const row = page.getByTestId("notifications-yir-row");
    await expect(row).toContainText("is in your Inbox each January. Turn this on to get it by email too.");
    const toggle = page.getByTestId("notifications-yir-toggle");
    await expect(toggle).not.toBeChecked();
    await row.locator(".kit-switch-track").click();
    await expect(toggle).toBeChecked();
    expect(patches).toContainEqual({ year_in_review_opt_in: true });
  });

  test("opens weekly letter preview and handles test push feedback cleanly", async ({ page }) => {
    await setupMemberSession(page, {
      pushResponse: {
        ok: false,
        status: "not_configured",
        detail: "No push destinations configured yet.",
      },
    });
    await page.goto("/settings/letters");

    await page.getByTestId("notifications-letter-preview").click();
    await expect(page.getByTestId("notifications-letter-preview-panel")).toBeVisible();
    await expect(page.getByTestId("notifications-letter-email-subject")).toContainText(
      "Sunday morning from your curator",
    );
    await page.getByTestId("notifications-letter-close").click();
    await expect(page.getByTestId("notifications-letter-preview-panel")).toHaveCount(0);

    await page.getByTestId("notifications-test-push").click();
    await expect(page.getByTestId("notifications-test-push-toast")).toContainText(
      "No push destinations configured yet.",
    );
  });

  test("stays clean on phone viewport with 44px controls and no horizontal overflow", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupMemberSession(page);
    await page.goto("/settings/letters");

    await expect(page.getByTestId("notifications-matrix")).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);

    for (const testId of [
      "notifications-cell-curator_note-email",
      "notifications-letter-preview",
      "notifications-test-push",
    ]) {
      const box = await page.getByTestId(testId).boundingBox();
      expect(box, `${testId} should have bounding box`).not.toBeNull();
      expect(box!.height, `${testId} height >= 44px`).toBeGreaterThanOrEqual(43.5);
      expect(box!.width, `${testId} width >= 44px`).toBeGreaterThanOrEqual(43.5);
    }

    await expect(page.getByTestId("notifications-email-input")).toHaveCSS("font-size", "16px");
  });

  for (const theme of ["dark", "light"] as const) {
    test(`axe-core clean in ${theme === "dark" ? "Lights Down" : "Lights Up"}`, async ({
      page,
    }) => {
      await setupMemberSession(page, {
        theme: theme === "dark" ? "lights_down" : "lights_up",
      });
      await page.addInitScript((chosenTheme) => {
        window.localStorage.setItem("projectionist:ui-theme", chosenTheme);
      }, theme);

      await page.goto("/settings/letters");
      await page.evaluate((chosenTheme) => {
        document.documentElement.setAttribute("data-theme", chosenTheme);
      }, theme);

      await expect(page.getByTestId("notifications-matrix")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include("[data-testid='settings-notifications']")
        .analyze();
      const serious = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(serious, JSON.stringify(serious, null, 2)).toEqual([]);
    });
  }
});
