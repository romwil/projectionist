import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Home", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("Home shows four stats, grouped Needs you, and one health strip", async ({ page }) => {
    await page.goto("/admin/home");
    await expect(page.getByRole("heading", { name: "Home", level: 1 })).toBeVisible();
    await expect(page.getByTestId("admin-overview-stats")).toBeVisible();
    await expect(page.getByTestId("overview-stat-playing")).toBeVisible();
    await expect(page.getByTestId("overview-stat-week")).toBeVisible();
    await expect(page.getByTestId("overview-stat-library")).toBeVisible();
    await expect(page.getByTestId("overview-stat-live")).toBeVisible();
    await expect(page.getByTestId("owner-needs-attention")).toBeVisible();
    await expect(page.getByTestId("home-health-strip")).toBeVisible();
    await expect(page.getByTestId("home-health-server")).toBeVisible();
    await expect(page.getByTestId("home-health-playback")).toBeVisible();
    await expect(page.getByTestId("home-health-live")).toBeVisible();
    await expect(page.getByTestId("home-health-arrivals")).toBeVisible();
    await expect(page.getByTestId("home-health-backups")).toBeVisible();
    await expect(page.locator("body")).not.toContainText("Coming soon");
    await expect(page.getByTestId("household-health-hero")).toHaveCount(0);
    await expect(page.getByTestId("admin-library-pulse")).toHaveCount(0);
    await expect(page.getByTestId("stewardship-checklist")).toHaveCount(0);
    await expect(page.getByTestId("secrets-connections-card")).toHaveCount(0);
  });

  test("Needs you groups by cause, dismiss persists, Decline all asks once", async ({ page }) => {
    const dismissed = new Set<string>();
    let pending = 2;
    const overview = () => ({
      needs_attention: [],
      needs_you: [
        ...(dismissed.has("cause-setup")
          ? []
          : [
              {
                id: "cause-setup",
                kind: "setup",
                severity: "low",
                count: 2,
                title: "2 setup steps still to do",
                detail: "Connect Plex",
                to: "/admin/system/connections",
                bulk: [],
              },
            ]),
        ...(pending
          ? [
              {
                id: "cause-people",
                kind: "people",
                severity: "medium",
                count: pending,
                title: `${pending} people asked to join`,
                detail: "Oldest waiting less than a day.",
                to: "/admin/people/invites",
                bulk: ["decline_all"],
              },
            ]
          : []),
      ],
      watch: {
        hours_7d: 1.5,
        hours_14d: 1.5,
        daily_hours: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.5, 1],
        most_watched: { title: "Sample Film", hours: 1 },
      },
      setup: { items: [] },
      secrets: { services: [] },
      people_waiting: { requests: pending },
    });

    await page.route("**/api/admin/ops/overview", async (route) => {
      await route.fulfill({ json: overview() });
    });
    await page.route("**/api/admin/attention/*/dismiss", async (route) => {
      const url = route.request().url();
      const key = decodeURIComponent(url.split("/attention/")[1].split("/dismiss")[0]);
      dismissed.add(key);
      await route.fulfill({ json: { ok: true, key } });
    });
    await page.route("**/api/admin/access-requests/deny-all", async (route) => {
      pending = 0;
      await route.fulfill({ json: { denied: 2, items: [] } });
    });

    await page.goto("/admin/home");
    await expect(page.getByTestId("needs-you-cause-setup")).toBeVisible();
    await expect(page.getByTestId("needs-you-cause-people")).toBeVisible();
    await expect(page.getByTestId("overview-stat-week")).toContainText("1.5 h");
    await expect(page.getByTestId("overview-most-watched-row")).toContainText("Sample Film");
    await expect(page.getByTestId("home-hours-14d")).toBeVisible();

    await page.getByTestId("needs-you-dismiss-cause-setup").click();
    await expect(page.getByTestId("needs-you-cause-setup")).toHaveCount(0);
    await page.reload();
    await expect(page.getByTestId("needs-you-cause-setup")).toHaveCount(0);
    await expect(page.getByTestId("needs-you-cause-people")).toBeVisible();

    await page.getByTestId("needs-you-decline-all").click();
    await expect(page.getByTestId("confirm-modal")).toBeVisible();
    await page.getByTestId("confirm-modal-confirm").click();
    await expect(page.getByTestId("needs-you-cause-people")).toHaveCount(0);
  });

  test("setup checklist and secrets card left Home", async ({ page }) => {
    await page.goto("/admin/system/health");
    await expect(page.getByTestId("stewardship-checklist")).toBeVisible();
    await expect(page.getByTestId("admin-backup-snapshot")).toBeVisible();
    await page.goto("/admin/system/connections");
    await expect(page.getByTestId("secrets-connections-card")).toBeVisible();
  });
});
