import { test, expect } from "@playwright/test";

// "Back in a moment" (design/specs/system.md §6): covers the page while the
// server answers 503, keeps the route, and goes away when the server is back.
test.describe("Back in a moment", () => {
  test("covers the page while the server is down and lifts when it answers", async ({ page }) => {
    let down = true;
    await page.route("**/api/**", (route) =>
      down
        ? route.fulfill({ status: 503, contentType: "application/json", body: '{"detail":"restarting"}' })
        : route.fallback(),
    );
    await page.goto("/explore");
    const screen = page.getByTestId("back-soon");
    await expect(screen).toBeVisible();
    await expect(screen.getByRole("heading", { name: "Back in a moment" })).toBeVisible();
    await expect(page.getByTestId("back-soon-status")).toContainText(/Trying again (in \d+ s|now) · tried/);
    expect(new URL(page.url()).pathname).toBe("/explore");

    down = false;
    await expect(screen).toBeHidden({ timeout: 10_000 });
    expect(new URL(page.url()).pathname).toBe("/explore");
  });

  test("a single 404 does not cover the page", async ({ page }) => {
    await page.route("**/api/person/404404", (route) =>
      route.fulfill({ status: 404, contentType: "application/json", body: '{"detail":"Person not found"}' }),
    );
    await page.goto("/person/404404");
    await page.waitForTimeout(500);
    await expect(page.getByTestId("back-soon")).toHaveCount(0);
  });
});
