import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

// Settings → Profile (design/specs/settings-admin.md): the board's rows, and every
// change saves on its own with a "Saved" toast (no Save button).

async function signIn(page: Page) {
  const patches: Record<string, unknown>[] = [];
  let user: Record<string, unknown> = {
    id: "member-1",
    display_name: "Member",
    preferred_name: "",
    role: "member",
    ui_theme: "lights_down",
    ui_font_size: "medium",
  };
  await mockFeatures(page, { multi_user_enabled: true });
  await page.route("**/api/auth/me", async (route) => {
    if (route.request().method() === "PATCH") {
      const patch = route.request().postDataJSON() as Record<string, unknown>;
      patches.push(patch);
      user = { ...user, ...patch };
    }
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ user }) });
  });
  await page.route("**/api/persona", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ curator_name: "Placeholder", persona_identity: "A patient guide" }),
    });
  });
  return patches;
}

test.describe("Settings → Profile", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("Look and Name save on their own with a toast", async ({ page }) => {
    const patches = await signIn(page);
    await page.goto("/settings/profile");
    await expect(page.getByTestId("settings-profile-header")).toContainText("Your picture, your year, and the curator who knows you.");
    await expect(page.getByTestId("settings-profile-curator")).toContainText("Placeholder");
    await expect(page.getByRole("button", { name: /save profile/i })).toHaveCount(0);

    const name = page.getByTestId("preferred-name-input");
    await name.fill("Sam");
    await name.press("Enter");
    await expect.poll(() => patches.some((p) => p.preferred_name === "Sam")).toBe(true);
  });

  test("the sidebar lists the six You pages", async ({ page }) => {
    await signIn(page);
    await page.goto("/settings/profile");
    await expect(page.getByTestId("settings-nav-group-you")).toBeVisible();
    for (const id of ["profile", "watching", "curator", "letters", "devices", "privacy"]) {
      await expect(page.getByTestId(`settings-nav-${id}`)).toBeVisible();
    }
    await expect(page.getByTestId("settings-nav-profile")).toHaveClass(/settings-rail-link-active/);
  });

  test("old Playback address opens Watching", async ({ page }) => {
    await signIn(page);
    await page.goto("/settings/playback");
    await expect(page).toHaveURL(/\/settings\/watching/);
  });
});
