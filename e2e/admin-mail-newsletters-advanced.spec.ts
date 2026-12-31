import { expect, test, type Response } from "@playwright/test";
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

    await page.getByTestId("mail-provider-select").selectOption("smtp");
    await expect(page.getByTestId("mail-smtp-host")).toBeVisible();
    await expect(page.getByTestId("mail-smtp-port")).toBeVisible();
    for (const testId of ["mail-enabled-toggle", "mail-smtp-tls-toggle", "apprise-enabled-toggle"]) {
      await expect(page.getByTestId(testId).locator(".settings-switch-label")).toHaveClass(/sr-only/);
    }

    await page.goto("/admin/letters/owner-alerts");
    await expect(page.getByTestId("mail-owner-alerts-card")).toBeVisible();
    for (const kind of ["backup", "secrets", "people", "recovery"]) {
      await expect(page.getByTestId(`owner-alert-${kind}`)).toBeVisible();
    }
    await expect(page.getByTestId("owner-alerts-no-channel")).toBeVisible();
  });

  test("Mail & alerts keeps a Needs attention switch turned off", async ({ page }) => {
    const isSave = (resp: Response) => resp.url().includes("/api/admin/owner-alerts") && resp.request().method() === "PUT";
    const people = () => page.getByTestId("owner-alert-people-toggle");
    await page.goto("/admin/letters/owner-alerts");
    await expect(people().locator("input")).toBeChecked();
    const saved = page.waitForResponse(isSave);
    await people().locator(".settings-switch").click();
    expect((await saved).status()).toBe(200);
    await page.reload();
    await expect(people().locator("input")).not.toBeChecked();
    const restored = page.waitForResponse(isSave);
    await people().locator(".settings-switch").click();
    expect((await restored).status()).toBe(200);
  });

  test("Mail & alerts puts a switch back when its save and the reload both fail", async ({ page }) => {
    const people = () => page.getByTestId("owner-alert-people-toggle");
    await page.goto("/admin/letters/owner-alerts");
    await expect(people().locator("input")).toBeChecked();
    await page.route("**/api/admin/owner-alerts", (route) =>
      route.fulfill({ status: 500, contentType: "application/json", body: JSON.stringify({ detail: "Save failed" }) }),
    );
    await people().locator(".settings-switch").click();
    await expect(page.getByTestId("owner-alerts-error")).toBeVisible();
    await expect(people().locator("input")).toBeChecked();
  });

  test("Newsletters renders Weekly, House, Year in review, and Sent cards", async ({ page }) => {
    await page.goto("/admin/newsletters");
    await expect(page.getByTestId("admin-newsletters")).toBeVisible();
    await expect(page.getByTestId("newsletters-weekly-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-house-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-letter-weekly").getByRole("switch")).toHaveCount(1);
    await expect(page.getByTestId("newsletters-letter-email").getByRole("switch")).toHaveCount(1);

    await page.goto("/admin/letters/year-in-review");
    await expect(page.getByTestId("newsletters-yir-card")).toBeVisible();
    await expect(page.getByTestId("newsletters-open-yir")).toBeVisible();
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
