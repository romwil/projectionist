import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

const NEW_URLS = [
  "/admin/home",
  "/admin/watching/how-it-plays",
  "/admin/watching/before-the-film",
  "/admin/watching/copies",
  "/admin/watching/playability",
  "/admin/library/plex",
  "/admin/library/arrivals",
  "/admin/library/fix-ups",
  "/admin/library/requests",
  "/admin/library/knowledge",
  "/admin/library/cleanup",
  "/admin/live/channels",
  "/admin/live/antenna",
  "/admin/live/filler",
  "/admin/live/weather",
  "/admin/live/lobby",
  "/admin/live/holidays",
  "/admin/people/members",
  "/admin/people/invites",
  "/admin/people/sign-in",
  "/admin/people/youth",
  "/admin/people/curators",
  "/admin/people/messages",
  "/admin/letters/email",
  "/admin/letters/owner-alerts",
  "/admin/letters/letters",
  "/admin/letters/year-in-review",
  "/admin/system/connections",
  "/admin/system/health",
  "/admin/system/tasks",
  "/admin/system/logs",
  "/admin/system/network",
  "/admin/system/advanced",
];

const OLD_REDIRECTS: Array<[string, RegExp]> = [
  ["/admin", /\/admin\/home/],
  ["/admin/overview", /\/admin\/home/],
  ["/admin/playback", /\/admin\/watching\/how-it-plays/],
  ["/admin/libraries", /\/admin\/library\/plex/],
  ["/admin/dashboard", /\/admin\/library\/cleanup/],
  ["/admin/issues", /\/admin\/library\/fix-ups/],
  ["/admin/sync", /\/admin\/library\/plex/],
  ["/admin/seerr", /\/admin\/library\/requests/],
  ["/admin/taxonomy", /\/admin\/library\/knowledge/],
  ["/admin/live-channels", /\/admin\/live\/channels/],
  ["/admin/live", /\/admin\/live\/channels/],
  ["/admin/lobby", /\/admin\/live\/lobby/],
  ["/admin/holidays", /\/admin\/live\/holidays/],
  ["/admin/household", /\/admin\/people\/members/],
  ["/admin/members", /\/admin\/people\/members/],
  ["/admin/access", /\/admin\/people\/invites/],
  ["/admin/youth", /\/admin\/people\/youth/],
  ["/admin/persona", /\/admin\/people\/curators/],
  ["/admin/messages", /\/admin\/people\/messages/],
  ["/admin/mail", /\/admin\/letters\/email/],
  ["/admin/newsletters", /\/admin\/letters\/letters/],
  ["/admin/connections", /\/admin\/system\/connections/],
  ["/admin/health", /\/admin\/system\/health/],
  ["/admin/tasks", /\/admin\/system\/tasks/],
  ["/admin/logs", /\/admin\/system\/logs/],
  ["/admin/advanced", /\/admin\/system\/advanced/],
];

test.describe("Admin shell: seven areas", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("every new sub-page opens, and Home still shows Needs you", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    for (const url of NEW_URLS) {
      await page.goto(url);
      await expect(page.getByTestId("admin-layout")).toBeVisible();
      await expect(page.getByTestId("admin-page-frame")).toBeVisible();
      await expect(page.getByTestId("admin-page-crumb")).toBeVisible();
      await expect(page.getByTestId("app-footer")).toBeVisible();
    }
    await page.goto("/admin/home");
    await expect(page.getByTestId("admin-overview-page")).toBeVisible();
    await expect(page.getByTestId("owner-needs-attention")).toBeVisible();
    await page.goto("/admin/watching/how-it-plays");
    await expect(page.getByTestId("play-through-mode")).toBeVisible();
    await page.goto("/admin/watching/before-the-film");
    await expect(page.getByTestId("preroll-play-card")).toBeVisible();
  });

  test("every old Admin URL redirects to its new home", async ({ page }) => {
    for (const [from, to] of OLD_REDIRECTS) {
      await page.goto(from);
      await expect(page).toHaveURL(to);
      await expect(page.getByTestId("admin-layout")).toBeVisible();
    }
  });

  test("desktop rail is visible at 1440 and the two menus show at 1024", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/admin/watching/how-it-plays");
    await expect(page.getByTestId("admin-rail")).toBeVisible();
    await expect(page.getByTestId("admin-nav-area-watching")).toBeVisible();
    await expect(page.getByTestId("admin-nav-how-it-plays")).toBeVisible();
    await expect(page.getByTestId("admin-section-menu")).toBeHidden();
    await expect(page.getByTestId("primary-bottom-nav")).toHaveCount(0);

    await expect(page.getByTestId("app-footer")).toHaveCSS("position", "static");
    await page.getByTestId("app-footer").scrollIntoViewIfNeeded();
    const footer = await page.getByTestId("app-footer").boundingBox();
    const lastCard = await page.getByTestId("play-through-mode").boundingBox();
    expect(footer && lastCard && footer.y >= lastCard.y + lastCard.height - 2).toBeTruthy();

    await page.setViewportSize({ width: 1024, height: 800 });
    await expect(page.getByTestId("admin-rail")).toBeHidden();
    await expect(page.getByTestId("admin-section-menu")).toBeVisible();
    await expect(page.getByTestId("admin-area-select")).toBeVisible();
    await expect(page.getByTestId("admin-subpage-select")).toBeVisible();
    await expect(page.getByTestId("primary-bottom-nav")).toHaveCount(0);
  });
});
