/**
 * People is six sub-pages. Each opens with a status strip and hides Coming soon.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin People", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
  });

  test("each People sub-page opens, has a status strip, and has no Coming soon", async ({ page }) => {
    await page.goto("/admin/people/members");
    await expect(page.getByTestId("people-members-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/people/invites");
    await expect(page.getByTestId("people-invites-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/people/sign-in");
    await expect(page.getByTestId("people-sign-in-status")).toBeVisible();
    await expect(page.getByTestId("multi-user-enabled-toggle")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/people/youth");
    await expect(page.getByTestId("people-youth-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/people/curators");
    await expect(page.getByTestId("persona-section")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/people/messages");
    await expect(page.getByTestId("people-messages-status")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("tables on Admin pages don't push a phone's page sideways", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const [url, table] of [
      ["/admin/system/tasks", "scheduled-tasks-table"],
      ["/admin/library/plex", "libraries-panel-sync"],
    ]) {
      await page.goto(url);
      if (url.startsWith("/admin/system/tasks")) await page.getByTestId("tasks-view-all").click();
      await expect(page.getByTestId(table)).toBeVisible();
      const over = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(over, url).toBeLessThanOrEqual(0);
    }
  });

  test("owner changes one real setting on People pages that have one", async ({ page }) => {
    await page.goto("/admin/people/sign-in");
    const signIn = page.getByTestId("multi-user-enabled-toggle").locator("input");
    const wasOn = await signIn.isChecked();
    await page.getByTestId("multi-user-enabled-toggle").click();
    await expect(signIn).toBeChecked({ checked: !wasOn });

    await page.goto("/admin/people/youth");
    await page.getByTestId("youth-max-rating").selectOption("PG");
    await expect(page.getByTestId("youth-settings-status")).toContainText("PG");

    await page.goto("/admin/people/invites");
    await page.getByTestId("invite-only-toggle").click();
    await expect(page.getByTestId("invite-join-rules-status")).toBeVisible();
  });
});
