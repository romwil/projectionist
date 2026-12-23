import { expect, test } from "@playwright/test";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Mail & alerts, Newsletters, and Advanced board kit", () => {
  test.beforeEach(async ({ request }) => {
    await completeOnboardingViaApi(request);
  });

  test("Mail & alerts renders two-column Outbound email, Push, and Alerts cards", async ({ page }) => {
    await page.goto("/admin/mail");
    await expect(page.getByTestId("admin-mail")).toBeVisible();
    await expect(page.getByTestId("mail-transport-panel")).toBeVisible();
    await expect(page.getByTestId("mail-apprise-panel")).toBeVisible();
    await expect(page.getByTestId("mail-owner-alerts-card")).toBeVisible();

    await page.getByTestId("mail-provider-select").selectOption("smtp");
    await expect(page.getByTestId("mail-smtp-host")).toBeVisible();
    await expect(page.getByTestId("mail-smtp-port")).toBeVisible();
    for (const testId of ["mail-enabled-toggle", "mail-smtp-tls-toggle", "apprise-enabled-toggle"]) {
      await expect(page.getByTestId(testId).locator(".settings-switch-label")).toHaveClass(/sr-only/);
    }
  });

  test("Newsletters renders Weekly, House, Year in review, and Sent cards", async ({ page }) => {
    await page.goto("/admin/newsletters");
    await expect(page.getByTestId("admin-newsletters")).toBeVisible();
    await expect(page.getByTestId("newsletters-weekly-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-house-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-yir-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-sent-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-open-yir")).toBeVisible();
    await expect(page.getByTestId("newsletters-letter-weekly").getByRole("switch")).toHaveCount(1);
    await expect(page.getByTestId("newsletters-letter-email").getByRole("switch")).toHaveCount(1);
  });

  test("Advanced renders board cards, careful danger dialogs, and fits mobile width", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/admin/advanced");
    await expect(page.getByTestId("advanced-settings")).toBeVisible();
    await expect(page.getByTestId("advanced-config-card")).toBeVisible();
    await expect(page.getByTestId("advanced-llm-card")).toBeVisible();
    await expect(page.getByTestId("advanced-support-card")).toBeVisible();
    await expect(page.getByTestId("advanced-danger-card")).toBeVisible();

    await page.getByTestId("advanced-restart-btn").click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.getByRole("button", { name: "Cancel" }).click();

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(2);
  });
});
