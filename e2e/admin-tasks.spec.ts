import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Tasks (design/boards/settings-admin/admin-tasks): Task (icon, name,
// schedule), Last run, a status pill and one action per row.

test.describe("Admin → Tasks", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("the table has the board's columns, a pill and one action per row", async ({ page }) => {
    await page.goto("/admin/tasks");
    await expect(page.getByRole("heading", { level: 2, name: "Tasks" })).toBeVisible();
    await page.getByTestId("tasks-view-all").click();
    const table = page.getByTestId("scheduled-tasks-table");
    await expect(table.locator("thead th")).toHaveText(["Task", "Last run", "Status", "Action"]);
    const firstRow = table.locator("tbody tr.scheduled-task-row").first();
    await expect(firstRow).toBeVisible();
    await expect(firstRow.locator(".kit-pill")).toHaveCount(1);
    await expect(firstRow.locator("button")).toHaveCount(1);
    await expect(firstRow.locator(".scheduled-task-icon")).toBeVisible();
  });
});
