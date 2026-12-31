import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, mockSetupStatus } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

const STEP = {
  detail: "Your owner code is needed to finish signing in.",
  code_required: true,
  set_up: true,
  name: "sam.example",
  method: "plex_pin",
  expires_in_seconds: 600,
};
const RECOVERY = ["aaaa-1111", "bbbb-2222", "cccc-3333", "dddd-4444"];

async function noSidewaysScroll(page: Page) {
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
  ).toBeLessThanOrEqual(0);
}

/** Signed out, with Plex already approved in its own window. */
async function plexSignIn(page: Page, step: object = STEP) {
  let signedIn = false;
  const sent: unknown[] = [];
  await mockCuratorApis(page);
  await mockFeatures(page, { multi_user_enabled: true, auth_methods: ["plex"] });
  await page.route("**/api/auth/me", (route) =>
    signedIn
      ? route.fulfill({
          json: { authenticated: true, user: { id: "o", display_name: "Sam", role: "owner" } },
        })
      : route.fulfill({ status: 401, json: { detail: "Sign in" } }),
  );
  await page.route("**/api/auth/plex/pin", (route) =>
    route.fulfill({ json: { id: 7, auth_url: "about:blank" } }),
  );
  await page.route("**/api/auth/plex/pin/7", (route) => route.fulfill({ status: 401, json: step }));
  await page.route("**/api/auth/owner-code/step", (route) => {
    if (route.request().method() === "DELETE") return route.fulfill({ json: { status: "gone" } });
    if (route.request().method() === "GET") return route.fulfill({ json: step });
    const { code } = route.request().postDataJSON() as { code: string };
    sent.push(code);
    if (code === "999999") {
      return route.fulfill({ status: 410, json: { detail: "That took too long. Start signing in again." } });
    }
    if (code !== "123456" && code !== "aaaa-1111") {
      return route.fulfill({ status: 403, json: { detail: "That code is wrong." } });
    }
    signedIn = true;
    return route.fulfill({ json: { authenticated: true, user: { id: "o", role: "owner" } } });
  });
  await page.goto("/login");
  await page.getByTestId("sign-in-with-plex").click();
  await expect(page.getByTestId("owner-code-step")).toBeVisible();
  return sent;
}

/** A signed-in owner. */
async function asOwner(page: Page, features: object = {}) {
  await mockCuratorApis(page);
  await mockFeatures(page, { multi_user_enabled: true, ...features });
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      json: { authenticated: true, user: { id: "o", display_name: "Sam", role: "owner" } },
    }),
  );
  await page.route("**/api/devices", (route) => route.fulfill({ json: { devices: [] } }));
}

const status = (over: object = {}) => ({
  available: true,
  mode: "ask",
  set_up: false,
  recovery_codes_left: 0,
  remind: true,
  ...over,
});

test.describe("Owner code: signing in", () => {
  test("Plex leads to the code, a wrong one can be corrected, a paste sends it", async ({ page }) => {
    const sent = await plexSignIn(page);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Your code, please");
    await expect(page.getByTestId("owner-code-step")).toContainText("Signed in with Plex as sam.example");
    const input = page.getByTestId("owner-code-input");
    await expect(input).toBeFocused();
    await expect(input).toHaveAttribute("autocomplete", "one-time-code");
    await input.fill("000000");
    await expect(page.getByTestId("owner-code-problem")).toHaveText("That code is wrong.");
    await expect(input).toHaveValue("");
    await expect(input).toBeFocused();
    await input.fill("123 456");
    await expect(page.getByTestId("owner-code-step")).toHaveCount(0);
    expect(sent).toEqual(["000000", "123456"]);
    await expect(page).not.toHaveURL(/login/);
  });

  test("a recovery code works too", async ({ page }) => {
    await plexSignIn(page);
    await page.getByTestId("owner-code-swap").click();
    await page.getByTestId("owner-code-recovery").fill("aaaa-1111");
    await page.getByTestId("owner-code-continue").click();
    await expect(page.getByTestId("owner-code-step")).toHaveCount(0);
  });

  test("Not you, and running out of time, go back to the sign-in page", async ({ page }) => {
    await plexSignIn(page);
    await page.getByTestId("owner-code-leave").click();
    await expect(page.getByTestId("login-page")).toBeVisible();
    await expect(page.getByTestId("auth-signin-error")).toHaveCount(0);
    await page.getByTestId("sign-in-with-plex").click();
    await page.getByTestId("owner-code-input").fill("999999");
    await expect(page.getByTestId("auth-signin-error")).toContainText("took too long");
  });

  test("single sign-on comes back to the code", async ({ page }) => {
    await plexSignIn(page, { ...STEP, method: "oidc" });
    await page.goto("/login?step=code");
    await expect(page.getByTestId("owner-code-step")).toContainText("Signed in with single sign-on");
  });

  test("an owner without a code is told how to get in", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await plexSignIn(page, { ...STEP, set_up: false });
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in from home first");
    await expect(page.getByTestId("owner-code-recovery")).toBeVisible();
    await noSidewaysScroll(page);
  });
});

test.describe("Owner code: setting one up", () => {
  for (const width of [1440, 390]) {
    test(`from the banner to on, at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      await asOwner(page, { owner_code_reminder: true });
      await page.route("**/api/auth/owner-code", (route) => route.fulfill({ json: status() }));
      await page.route("**/api/auth/owner-code/setup", (route) =>
        route.fulfill({
          json: { secret: "ABCDEFGHIJKLMNOP", otpauth_uri: "otpauth://totp/x?secret=ABCDEFGHIJKLMNOP" },
        }),
      );
      await page.route("**/api/auth/owner-code/setup/check", (route) => {
        const { code } = route.request().postDataJSON() as { code: string };
        return code === "123456"
          ? route.fulfill({ json: { recovery_codes: RECOVERY } })
          : route.fulfill({ status: 400, json: { detail: "That code doesn't match." } });
      });
      await page.route("**/api/auth/owner-code/setup/finish", (route) =>
        route.fulfill({ json: status({ set_up: true, recovery_codes_left: 8, remind: false }) }),
      );

      await page.goto("/explore");
      await expect(page.getByTestId("owner-code-banner")).toContainText("Add an owner code");
      await page.getByTestId("owner-code-banner-link").click();
      const sheet = page.getByTestId("owner-code-setup");
      await expect(sheet.locator(".oc-qr svg")).toBeVisible();
      await sheet.getByRole("button", { name: "Show the key" }).click();
      await expect(page.getByTestId("owner-code-key")).toHaveText("ABCD EFGH IJKL MNOP");
      await noSidewaysScroll(page);
      await expect(page.getByTestId("owner-code-turn-on")).toBeDisabled();
      await page.getByTestId("owner-code-check").fill("000000");
      await expect(page.getByTestId("owner-code-setup-problem")).toContainText("match");
      await page.getByTestId("owner-code-check").fill("123456");
      await expect(page.getByTestId("owner-code-matches")).toBeVisible();
      await expect(page.getByTestId("owner-code-recovery-codes").locator("li")).toHaveCount(4);
      const saved = page.waitForEvent("download");
      await sheet.getByRole("button", { name: "Download" }).click();
      expect((await saved).suggestedFilename()).toBe("projectionist-recovery-codes.txt");
      await page.getByTestId("owner-code-turn-on").click();
      await expect(sheet).toHaveCount(0);
      await expect(page.getByTestId("owner-code-status")).toContainText("On. 8 recovery codes left.");
    });
  }

  test("replacing a code asks for the current one", async ({ page }) => {
    await asOwner(page);
    let started: unknown = null;
    await page.route("**/api/auth/owner-code", (route) =>
      route.fulfill({ json: status({ set_up: true, recovery_codes_left: 1, remind: false }) }),
    );
    await page.route("**/api/auth/owner-code/setup", (route) => {
      started = route.request().postDataJSON();
      return route.fulfill({ json: { secret: "ABCD", otpauth_uri: "otpauth://totp/x?secret=ABCD" } });
    });
    await page.goto("/settings/apple-tv");
    await expect(page.getByTestId("owner-code-status")).toContainText("1 recovery code left");
    await page.getByTestId("owner-code-open").click();
    expect(started).toBeNull();
    await page.getByTestId("owner-code-current").fill("123456");
    await page.getByRole("button", { name: "Continue" }).last().click();
    await expect(page.locator(".oc-qr svg")).toBeVisible();
    expect(started).toEqual({ code: "123456" });
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("owner-code-setup")).toHaveCount(0);
  });

  test("changing when it is asked takes the owner's code", async ({ page, request }) => {
    await completeOnboardingViaApi(request);
    await asOwner(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    let saved: unknown = null;
    await page.route("**/api/auth/owner-code", (route) =>
      route.fulfill({ json: status({ mode: "off", set_up: true, remind: false }) }),
    );
    await page.route("**/api/auth/owner-code/mode", (route) => {
      saved = route.request().postDataJSON();
      return route.fulfill({ json: status({ mode: "require", set_up: true, remind: false }) });
    });
    await page.goto("/admin/people/sign-in");
    const household = page.getByTestId("multi-user-enabled-toggle");
    if (!(await household.locator("input").isChecked())) await household.click();
    await expect(page.getByTestId("owner-code-mode-select")).toHaveValue("off");
    await expect(page.getByTestId("owner-code-mode-save")).toHaveCount(0);
    await page.getByTestId("owner-code-mode-select").selectOption("require");
    await expect(page.getByTestId("owner-code-mode-save")).toBeDisabled();
    await page.getByTestId("owner-code-mode-code").fill("123456");
    await page.getByTestId("owner-code-mode-save").click();
    await expect(page.getByTestId("owner-code-mode-save")).toHaveCount(0);
    expect(saved).toEqual({ mode: "require", code: "123456" });
  });

  for (const [name, over, waits] of [
    ["an owner without a code can't turn it off", {}, false],
    [
      "a new code can't turn it down yet",
      { set_up: true, remind: false, can_lower_at: Date.now() / 1000 + 3600 },
      true,
    ],
  ] as const) {
    test(name, async ({ page, request }) => {
      await completeOnboardingViaApi(request);
      await asOwner(page);
      await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
      await page.route("**/api/auth/owner-code", (route) => route.fulfill({ json: status(over) }));
      await page.goto("/admin/people/sign-in");
      const household = page.getByTestId("multi-user-enabled-toggle");
      if (!(await household.locator("input").isChecked())) await household.click();
      await page.getByTestId("owner-code-mode-select").selectOption("off");
      await expect(page.getByTestId("owner-code-mode-save")).toBeDisabled();
      await expect(page.getByTestId("owner-code-mode-code")).toHaveCount(0);
      await expect(page.getByTestId("owner-code-mode-wait")).toHaveCount(waits ? 1 : 0);
      if (!waits) {
        await expect(page.getByTestId("owner-code-mode")).toContainText("Set up your own code first");
      }
    });
  }
});

test.describe("Owner code: approving a device", () => {
  const ask = (over: object = {}) => ({
    kind: "browser",
    label: "Kitchen",
    code: "K7Q-4ZP",
    asked_from: "outside",
    asked_at: Date.now() / 1000,
    expires_at: Date.now() / 1000 + 300,
    needs: "code",
    ...over,
  });

  test("says it is from outside, and needs the owner's code", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await asOwner(page);
    let sent: unknown = null;
    await page.route("**/api/auth/device-code/look", (route) => route.fulfill({ json: ask() }));
    await page.route("**/api/auth/device-code/approve", (route) => {
      sent = route.request().postDataJSON();
      return route.fulfill({ json: { status: "approved", label: "Kitchen" } });
    });
    await page.goto("/link?code=K7Q-4ZP");
    await page.getByTestId("device-link-approve").click();
    const card = page.getByTestId("device-approval");
    await expect(card).toContainText("Let this device sign in as Sam?");
    await expect(card).toContainText("Only approve this if you started it.");
    await expect(page.getByTestId("device-approval-where")).toHaveText("Outside your home");
    await expect(page.getByTestId("device-approval-where")).toHaveAttribute("data-outside", "true");
    await expect(page.getByTestId("device-approval-approve")).toBeDisabled();
    await noSidewaysScroll(page);
    await page.getByTestId("device-approval-code").fill("123456");
    expect(sent).toBeNull();
    await page.getByTestId("device-approval-approve").click();
    await expect(page.getByTestId("device-link-success")).toBeVisible();
    expect(sent).toEqual({ code: "K7Q-4ZP", owner_code: "123456" });
  });

  test("Not me ends the code", async ({ page }) => {
    await asOwner(page);
    let refused: unknown = null;
    await page.route("**/api/auth/device-code/look", (route) => route.fulfill({ json: ask() }));
    await page.route("**/api/auth/device-code/refuse", (route) => {
      refused = route.request().postDataJSON();
      return route.fulfill({ json: { status: "refused" } });
    });
    await page.goto("/link?code=K7Q-4ZP");
    await page.getByTestId("device-link-approve").click();
    await page.getByTestId("device-approval-refuse").click();
    await expect(page.getByTestId("device-link-error")).toContainText("Refused");
    expect(refused).toEqual({ code: "K7Q-4ZP" });
  });

  test("an owner who has to set one up first can't approve", async ({ page }) => {
    await asOwner(page);
    await page.route("**/api/auth/device-code/look", (route) =>
      route.fulfill({ json: ask({ needs: "set_up" }) }),
    );
    await page.goto("/link?code=K7Q-4ZP");
    await page.getByTestId("device-link-approve").click();
    await expect(page.getByTestId("device-approval-set-up")).toBeVisible();
    await expect(page.getByTestId("device-approval-approve")).toBeDisabled();
  });
});

test.describe("Owner code: accessibility", () => {
  for (const theme of ["lights_down", "lights_up"]) {
    test(`the step, the approval and the sheet pass axe in ${theme}`, async ({ page }) => {
      await page.addInitScript((value) => localStorage.setItem("projectionist.ui_theme", value), theme);
      const check = async (selector: string) => {
        await page.evaluate(() => document.fonts.ready.then(() => undefined));
        const found = await new AxeBuilder({ page })
          .include(selector)
          .withTags(["wcag2a", "wcag2aa"])
          .analyze();
        expect(found.violations.map((v) => [v.id, v.nodes[0]?.failureSummary])).toEqual([]);
      };
      await plexSignIn(page);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.replace("_", "-"));
      await check(".oc-stage");

      await asOwner(page);
      await page.route("**/api/auth/device-code/look", (route) =>
        route.fulfill({
          json: {
            kind: "browser",
            label: "Kitchen",
            code: "K7Q-4ZP",
            asked_from: "outside",
            asked_at: Date.now() / 1000,
            expires_at: Date.now() / 1000 + 300,
            needs: "code",
          },
        }),
      );
      await page.goto("/link?code=K7Q-4ZP");
      await page.getByTestId("device-link-approve").click();
      await expect(page.getByTestId("device-approval")).toBeVisible();
      await check(".oc-approve");

      await page.route("**/api/auth/owner-code", (route) => route.fulfill({ json: status() }));
      await page.route("**/api/auth/owner-code/setup", (route) =>
        route.fulfill({ json: { secret: "ABCD", otpauth_uri: "otpauth://totp/x?secret=ABCD" } }),
      );
      await page.route("**/api/auth/owner-code/setup/check", (route) =>
        route.fulfill({ json: { recovery_codes: RECOVERY } }),
      );
      await page.goto("/settings/apple-tv?owner-code=1");
      await page.getByTestId("owner-code-check").fill("123456");
      await expect(page.getByTestId("owner-code-matches")).toBeVisible();
      await check(".oc-sheet");
    });
  }
});
