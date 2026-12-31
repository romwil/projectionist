/**
 * Letters & alerts is four sub-pages. Each opens with a status strip and hides Coming soon.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Letters & alerts", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
  });

  test("each Letters sub-page opens, has a status strip, and has no Coming soon", async ({ page }) => {
    await page.goto("/admin/letters/email");
    await expect(page.getByTestId("letters-email-status")).toBeVisible();
    await expect(page.getByTestId("mail-transport-panel")).toBeVisible();
    await expect(page.getByTestId("mail-apprise-panel")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/letters/owner-alerts");
    await expect(page.getByTestId("letters-owner-alerts-status")).toBeVisible();
    await expect(page.getByTestId("mail-owner-alerts-card")).toBeVisible();
    await expect(page.getByTestId("owner-security-notices-today")).toContainText(
      "A new sign-in goes to the owner’s inbox",
    );
    await expect(page.getByTestId("owner-security-channel-email")).toBeVisible();
    await expect(page.getByTestId("owner-security-channel-push")).toBeVisible();
    await expect(page.getByTestId("owner-security-channel-both")).toHaveText("Both");
    await expect(page.locator("body")).not.toContainText("Coming soon");

    await page.goto("/admin/letters/letters");
    await expect(page.getByTestId("letters-letters-status")).toBeVisible();
    await expect(page.getByTestId("newsletters-letter-weekly")).toBeVisible();
    await expect(page.getByTestId("newsletters-letter-email")).toBeVisible();
    await expect(page.getByTestId("newsletters-letter-preview")).toContainText("Preview this week’s");
    await expect(page.getByTestId("mail-previews-panel")).toBeVisible();
    await page.getByTestId("letters-more").locator("summary").click();
    await expect(page.getByTestId("weekly-digest")).toBeVisible();
    await expect(page.getByTestId("letters-weekly-rail")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
    await expect(page.locator("body")).not.toContainText("Delivery log");

    await page.goto("/admin/letters/year-in-review");
    await expect(page.getByTestId("letters-year-in-review-status")).toBeVisible();
    await expect(page.getByTestId("newsletters-yir-panel")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
  });

  test("owner changes one real setting on each Letters page that has one", async ({ page }) => {
    await page.goto("/admin/letters/email");
    const send = page.getByTestId("mail-enabled-toggle").locator("input");
    const wasOn = await send.isChecked();
    await page.getByTestId("mail-enabled-toggle").locator("label").click();
    await expect(send).toBeChecked({ checked: !wasOn });

    await page.goto("/admin/letters/owner-alerts");
    const people = page.getByTestId("owner-alert-people-toggle");
    await expect(people).toBeVisible();
    const peopleOn = await people.locator("input").isChecked();
    const isAlertSave = (resp: { url: () => string; request: () => { method: () => string } }) =>
      resp.url().includes("/api/admin/owner-alerts") && resp.request().method() === "PUT";
    const savedOff = page.waitForResponse(isAlertSave);
    await people.locator(".settings-switch").click();
    expect((await savedOff).status()).toBe(200);
    await expect(people.locator("input")).toBeChecked({ checked: !peopleOn });
    const savedOn = page.waitForResponse(isAlertSave);
    await people.locator(".settings-switch").click();
    expect((await savedOn).status()).toBe(200);
    await expect(people.locator("input")).toBeChecked({ checked: peopleOn });

    await page.goto("/admin/letters/letters");
    const weekly = page.getByTestId("newsletters-letter-weekly").getByRole("switch");
    const weeklyOn = await weekly.isChecked();
    await page.getByTestId("newsletters-letter-weekly").locator("label").click();
    await expect(weekly).toBeChecked({ checked: !weeklyOn });

    await page.goto("/admin/letters/year-in-review");
    const notify = page.getByTestId("newsletters-yir-notify-toggle").locator("input");
    const notifyOn = await notify.isChecked();
    await page.getByTestId("newsletters-yir-notify-toggle").locator("label").click();
    await expect(notify).toBeChecked({ checked: !notifyOn });
  });
});
