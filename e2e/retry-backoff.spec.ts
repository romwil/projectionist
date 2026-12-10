import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

/**
 * Brand v2 §04 failure states: retry backoff schedule (2 / 4 / 8 / 15 s cap),
 * visible mono host/last-seen/countdown readout, manual Retry button triggering
 * an immediate `/api/health` probe, and WCAG 2.1 AA contrast in both looks.
 */

async function stubSignedInExplore(page: Page) {
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        user: {
          id: "u1",
          username: "owner",
          display_name: "Owner",
          role: "owner",
          theme: "dark",
        },
        auth_enabled: true,
        local_bypass: false,
      }),
    }),
  );
  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ features: {}, capabilities: {} }),
    }),
  );
  await page.route("**/api/notifications**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], unread_count: 0 }),
    }),
  );
  await page.route("**/api/household-messages**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [] }),
    }),
  );
  await page.route("**/api/release-notes**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ current_version: "1.50.1", entries: [] }),
    }),
  );
}

test.describe("Brand v2 failure states and retry backoff", () => {
  test("BackSoonScreen backs off 2 → 4 → 8 → 15 s (capped) and Retry probes immediately", async ({
    page,
  }) => {
    await page.clock.install();
    let down = true;
    let healthCalls = 0;

    await page.route("**/api/**", (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/api/health") {
        healthCalls += 1;
        return down
          ? route.fulfill({
              status: 503,
              contentType: "application/json",
              body: '{"detail":"restarting"}',
            })
          : route.fulfill({
              status: 200,
              contentType: "application/json",
              body: '{"status":"ok"}',
            });
      }
      return down
        ? route.fulfill({
            status: 503,
            contentType: "application/json",
            body: '{"detail":"restarting"}',
          })
        : route.fallback();
    });

    await page.goto("/explore");
    const screen = page.getByTestId("back-soon");
    await expect(screen).toBeVisible();

    // Preserves Brief 25's blueprint projector illustration.
    await expect(screen.getByTestId("projector-illustration")).toBeVisible();

    const meta = page.getByTestId("back-soon-meta");
    const host = new URL(page.url()).host;
    await expect(meta).toContainText(host);
    await expect(meta).toContainText(/last seen \d{2}:\d{2} · retry 0:0[12]/);
    await expect(screen).toHaveAttribute("data-backoff-ms", "2000");

    // Contrast check in Lights Down and Lights Up.
    const darkAudit = await new AxeBuilder({ page })
      .include('[data-testid="back-soon"]')
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(darkAudit.violations).toEqual([]);

    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
    const lightAudit = await new AxeBuilder({ page })
      .include('[data-testid="back-soon"]')
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(lightAudit.violations).toEqual([]);
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));

    // Step 1 -> 2: 2 s wait elapses, advances to 4 s.
    await page.clock.runFor(2100);
    await expect(screen).toHaveAttribute("data-backoff-ms", "4000");
    await expect(meta).toContainText(/retry 0:0[34]/);

    // Step 2 -> 3: 4 s wait elapses, advances to 8 s.
    await page.clock.runFor(4100);
    await expect(screen).toHaveAttribute("data-backoff-ms", "8000");
    await expect(meta).toContainText(/retry 0:0[78]/);

    // Step 3 -> 4: 8 s wait elapses, advances to 15 s cap.
    await page.clock.runFor(8100);
    await expect(screen).toHaveAttribute("data-backoff-ms", "15000");
    await expect(meta).toContainText(/retry 0:1[45]/);

    // Step 4 -> 5: 15 s wait elapses, stays capped at 15 s.
    await page.clock.runFor(15100);
    await expect(screen).toHaveAttribute("data-backoff-ms", "15000");
    await expect(screen).toHaveAttribute("data-attempt", "5");

    // Manual Retry triggers an immediate `/api/health` probe without waiting 15 s.
    const callsBeforeRetry = healthCalls;
    down = false;
    await page.getByTestId("back-soon-retry").click();
    await expect(screen).toBeHidden();
    expect(healthCalls).toBeGreaterThan(callsBeforeRetry);
  });

  test("OfflineBar shows host/last-seen/countdown, backs off 2/4/8/15 s, and Retry probes immediately", async ({
    page,
  }) => {
    await page.clock.install();
    await stubSignedInExplore(page);

    let healthDown = false;
    let counting = false;
    let healthCalls = 0;
    await page.route("**/api/health", (route) => {
      if (counting) healthCalls += 1;
      return healthDown
        ? route.fulfill({
            status: 503,
            contentType: "application/json",
            body: '{"detail":"unreachable"}',
          })
        : route.fulfill({
            status: 200,
            contentType: "application/json",
            body: '{"status":"ok"}',
          });
    });

    await page.goto("/missing-reel-route");
    await expect(page.getByTestId("primary-topbar")).toBeVisible();

    // Go offline while keeping page.route active so `/api/health` probes are observable.
    healthDown = true;
    counting = true;
    await page.evaluate(() => {
      Object.defineProperty(navigator, "onLine", {
        configurable: true,
        get: () => false,
      });
      window.dispatchEvent(new Event("offline"));
    });

    const bar = page.getByTestId("offline-bar");
    const meta = page.getByTestId("offline-bar-meta");
    const host = new URL(page.url()).host;

    await expect(bar).toBeVisible();
    await expect(bar).toContainText("Can’t reach Projectionist");
    await expect(meta).toContainText(host);
    await expect(meta).toContainText(/last seen \d{2}:\d{2} · retry 0:0[12]/);
    await expect(bar).toHaveAttribute("data-backoff-ms", "2000");

    // Axe contrast check in both Lights Down and Lights Up.
    const darkAudit = await new AxeBuilder({ page })
      .include('[data-testid="offline-bar"]')
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(darkAudit.violations).toEqual([]);

    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
    const lightAudit = await new AxeBuilder({ page })
      .include('[data-testid="offline-bar"]')
      .withTags(["wcag2a", "wcag2aa"])
      .analyze();
    expect(lightAudit.violations).toEqual([]);
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));

    // Backoff schedule: 2 s -> 4 s -> 8 s -> 15 s -> 15 s cap.
    await page.clock.runFor(2100);
    await expect(bar).toHaveAttribute("data-backoff-ms", "4000");
    await expect(meta).toContainText(/retry 0:0[34]/);

    await page.clock.runFor(4100);
    await expect(bar).toHaveAttribute("data-backoff-ms", "8000");
    await expect(meta).toContainText(/retry 0:0[78]/);

    await page.clock.runFor(8100);
    await expect(bar).toHaveAttribute("data-backoff-ms", "15000");
    await expect(meta).toContainText(/retry 0:1[45]/);

    await page.clock.runFor(15100);
    await expect(bar).toHaveAttribute("data-backoff-ms", "15000");
    await expect(bar).toHaveAttribute("data-attempt", "5");

    // Clicking Retry immediately probes `/api/health` and clears the bar on 200.
    const callsBeforeRetry = healthCalls;
    healthDown = false;
    await page.getByTestId("offline-bar-retry").click();
    await expect(bar).toHaveCount(0);
    expect(healthCalls).toBeGreaterThan(callsBeforeRetry);
  });
});
