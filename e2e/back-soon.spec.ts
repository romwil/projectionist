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

  // A sign-in page in front of the app (Cloudflare Access, Authelia) answers an
  // expired session by redirecting every request to another site.
  test("asks for a sign-in when the page in front has expired, and refreshes into it", async ({ page }) => {
    let expired = false;
    await page.route("**/api/**", (route) =>
      expired
        ? route.fulfill({ status: 302, headers: { location: "https://login.example.test/access" } })
        : route.fallback(),
    );
    await page.goto("/explore");
    await expect(page.getByTestId("back-soon")).toHaveCount(0);

    expired = true;
    await page.evaluate(() => window.history.pushState({}, "", "/library?sort=year"));
    await page.evaluate(() => window.dispatchEvent(new PopStateEvent("popstate")));
    const screen = page.getByTestId("sign-in-again");
    await expect(screen).toBeVisible();
    await expect(screen.getByRole("heading", { name: "Sign in again" })).toBeVisible();
    await expect(page.getByTestId("back-soon")).toHaveCount(0);

    expired = false;
    const reloaded = page.waitForEvent("load");
    await screen.getByRole("button", { name: "Refresh and sign in" }).click();
    await reloaded;
    await expect(screen).toHaveCount(0);
    const url = new URL(page.url());
    expect(url.pathname + url.search).toBe("/library?sort=year");
  });

  test("lifts by itself after signing in from another tab", async ({ page }) => {
    let expired = true;
    await page.route("**/api/**", (route) =>
      expired
        ? route.fulfill({ status: 302, headers: { location: "https://login.example.test/access" } })
        : route.fallback(),
    );
    await page.goto("/explore");
    await expect(page.getByTestId("sign-in-again")).toBeVisible();
    expired = false;
    await expect(page.getByTestId("sign-in-again")).toHaveCount(0, { timeout: 10_000 });
  });

  // Authelia and proxy passwords may refuse a background request instead of redirecting it.
  test("asks for a sign-in when the page in front refuses", async ({ page }) => {
    let expired = false;
    await page.route("**/api/**", (route) =>
      expired ? route.fulfill({ status: 401, contentType: "text/html", body: "401 Unauthorized" }) : route.fallback(),
    );
    await page.goto("/explore");
    expired = true;
    await page.evaluate(() => window.history.pushState({}, "", "/library?sort=year"));
    await page.evaluate(() => window.dispatchEvent(new PopStateEvent("popstate")));
    await expect(page.getByTestId("sign-in-again")).toBeVisible();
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
