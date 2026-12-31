import { expect, test } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

test.describe("Finish setting up lives on Admin Home", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {
      multi_user_enabled: true,
      setup_reminder: true,
    });
    await mockAuthUser(page, {
      id: "owner-1",
      display_name: "Owner",
      role: "owner",
    });
  });

  test("does not show the old top-bar reminder", async ({ page }) => {
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await expect(page.getByTestId("setup-reminder-banner")).toHaveCount(0);
  });

  test("the bell does not carry Finish setting up", async ({ page }) => {
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-setup-reminder")).toHaveCount(0);
  });

  test("Admin Home shows Finish setting up from overview status", async ({ page }) => {
    await page.route("**/api/admin/ops/overview", async (route) => {
      await route.fulfill({
        json: {
          needs_you: [],
          watch: { hours_7d: 0, hours_14d: 0, daily_hours: [], most_watched: null },
          finish_setup: {
            done: 3,
            total: 9,
            hidden: false,
            complete: false,
            fingerprint: "owner_code,backup,mail,preroll,remote,antenna",
            items: [
              { id: "plex", label: "Plex", detail: "Library", to: "/admin/system/connections", button: "Connect Plex", status: "done" },
              { id: "curator", label: "Your curator", detail: "Name", to: "/admin/system/connections", button: "Name the curator", status: "done" },
              { id: "household", label: "Household", detail: "Invite", to: "/admin/people/invites", button: "Invite someone", status: "done" },
              { id: "owner_code", label: "Owner code", detail: "Code", to: "/settings/devices?owner-code=1", button: "Set up the code", status: "open" },
              { id: "backup", label: "Backups", detail: "Copy", to: "/admin/system/health#health-backups", button: "Open backups", status: "open" },
              { id: "mail", label: "Letters by email", detail: "Mail", to: "/admin/letters/email", button: "Turn on mail", status: "open" },
              { id: "preroll", label: "Before the film", detail: "Clips", to: "/admin/watching/before-the-film", button: "Choose clips", status: "open" },
              { id: "remote", label: "Watching from outside the home", detail: "Guide", to: "/admin/system/network", button: "Open the guide", status: "open" },
              { id: "antenna", label: "Antenna", detail: "Tuner", to: "/admin/live/antenna", button: "Set up antenna", status: "open" },
            ],
          },
        },
      });
    });
    await page.goto("/admin/home");
    await expect(page.getByTestId("finish-setup-card")).toBeVisible();
    await expect(page.getByTestId("finish-setup-progress")).toContainText("3 of 9");
    await expect(page.getByTestId("finish-setup-open-owner_code")).toHaveAttribute(
      "href",
      "/settings/devices?owner-code=1",
    );
  });
});
