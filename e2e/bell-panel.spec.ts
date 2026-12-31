import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

// The bell panel (design/specs/bell-v3.md): "For you" and "Needs you";
// Mark all read; Approve / Not now on an access request; pinned
// household message card (.bp-msg). Running work is one quiet line.

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

type Viewer = { id: string; display_name: string; role: string };
const OWNER: Viewer = { id: "owner-1", display_name: "Owner", role: "owner" };
const MEMBER: Viewer = { id: "member-1", display_name: "Member", role: "member" };

const ITEMS = [
  {
    id: "n-access",
    kind: "access-request",
    title: "Placeholder wants to join",
    body: "They asked from the sign-in page.",
    related_id: 7,
    created_at: 1_700_000_000,
  },
  {
    id: "n-share",
    kind: "recommendation",
    title: "Avery recommends a film",
    from_display_name: "Avery",
    created_at: 1_699_999_000,
  },
];

async function signIn(
  page: Page,
  viewer: Viewer,
  opts: { uiTheme?: "lights_down" | "lights_up" } = {},
) {
  await mockFeatures(page, { multi_user_enabled: true });
  await mockAuthUser(page, {
    ...viewer,
    ui_theme: opts.uiTheme ?? "lights_down",
  } as never);
}

async function mockInbox(page: Page) {
  const calls = { read: [] as unknown[], approved: [] as string[] };
  let unread = true;
  await page.route("**/api/notifications/read", async (route) => {
    calls.read.push(route.request().postDataJSON());
    unread = false;
    await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
  });
  await page.route("**/api/notifications?**", async (route) => {
    const items = ITEMS.map((item) => ({ ...item, read_at: unread ? null : 1_700_000_100 }));
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items, count: items.length, total: items.length, unread_count: unread ? 2 : 0, kinds: [] }),
    });
  });
  await page.route("**/api/admin/access-requests/*/approve", async (route) => {
    calls.approved.push(route.request().url());
    await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
  });
  await page.route("**/api/jobs", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    });
  });
  await page.route("**/api/session-approvals", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ approvals: [] }),
    });
  });
  await page.route("**/api/admin/scheduled-tasks", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          { name: "subtitle_fetch", description: "Fetch subtitles", running: true, progress: { current: 3, total: 12 } },
          { name: "backup", description: "Back up", last_status: "failed", last_finished_at: Date.now() / 1000 - 60, quarantine: { last_error: "Disk full" } },
        ],
      }),
    });
  });
  return calls;
}

test.describe("Bell panel", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.setViewportSize(DESKTOP);
  });

  test("owner: For you lists updates, Approve answers the request, Mark all read clears", async ({ page }) => {
    await signIn(page, OWNER);
    const calls = await mockInbox(page);
    await page.goto("/explore");

    await page.getByTestId("topbar-inbox-button").click();
    const panel = page.getByTestId("bell-panel");
    await expect(panel).toBeVisible();
    await expect(panel.getByTestId("bell-for-you").getByTestId("bell-item")).toHaveCount(1);
    await expect(panel.getByTestId("bell-item").first()).toContainText("Avery recommends a film");
    await panel.getByTestId("bell-tab-needs-you").click();
    await expect(panel.getByTestId("bell-item").first()).toContainText("Placeholder wants to join");
    await expect(panel.getByTestId("bell-decline")).toHaveText("Not now");

    await panel.getByTestId("bell-approve").click();
    await expect.poll(() => calls.approved.length).toBe(1);
    expect(calls.approved[0]).toContain("/admin/access-requests/7/approve");

    await panel.getByTestId("bell-tab-for-you").click();
    await panel.getByTestId("bell-mark-all").click();
    await expect.poll(() => calls.read.length).toBeGreaterThan(0);
    await expect(page.getByTestId("topbar-inbox-badge")).toHaveCount(0);

    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
  });

  test("owner: a Live Studio tune-up applies in one tap from the bell", async ({ page }) => {
    await signIn(page, OWNER);
    const calls = await mockInbox(page);
    const applied: string[] = [];
    await page.route("**/api/notifications?**", async (route) => {
      const items = [
        {
          id: "n-tune",
          kind: "live-studio",
          title: "Tune-up for Example Channel",
          body: "Play more Example Source: tuned in to 4 of 5 airings.",
          payload: { path: "/admin/live-channels/studio/ex/look", suggestion_id: "tu-1" },
          read_at: applied.length ? 1_700_000_100 : null,
          created_at: 1_700_000_000,
        },
      ];
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, count: 1, total: 1, unread_count: applied.length ? 0 : 1, kinds: [] }),
      });
    });
    await page.route("**/api/admin/live-studio/suggestions/*/apply", async (route) => {
      applied.push(route.request().url());
      await route.fulfill({ status: 200, contentType: "application/json", body: '{"ok":true,"added":0,"changed":1}' });
    });
    await page.goto("/explore");
    await page.getByTestId("topbar-inbox-button").click();
    const panel = page.getByTestId("bell-panel");
    await panel.getByTestId("bell-tab-needs-you").click();
    await expect(panel.getByTestId("bell-item")).toContainText("Tune-up for Example Channel");
    await panel.getByTestId("bell-apply").click();
    await expect.poll(() => applied.length).toBe(1);
    expect(applied[0]).toContain("/admin/live-studio/suggestions/tu-1/apply");
    await expect.poll(() => calls.read.length).toBeGreaterThan(0);
    await expect(panel.getByTestId("bell-apply")).toHaveCount(0);
  });

  test("owner: running work is one quiet line, and a failed job sits on Needs you", async ({ page }) => {
    await signIn(page, OWNER);
    await mockInbox(page);
    await page.goto("/explore");

    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-working")).toContainText("Fetch subtitles");
    await expect(page.getByTestId("bell-working")).toContainText("25%");
    await page.getByTestId("bell-tab-needs-you").click();
    await expect(page.getByTestId("bell-job-needsYou")).toContainText("Disk full");
  });

  test("member: Needs you has the request, and no Approve", async ({ page }) => {
    await signIn(page, MEMBER);
    await mockInbox(page);
    await page.goto("/explore");

    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-panel")).toBeVisible();
    await expect(page.getByTestId("bell-tab-activity")).toHaveCount(0);
    await page.getByTestId("bell-tab-needs-you").click();
    await expect(page.getByTestId("bell-item").first()).toContainText("Placeholder wants to join");
    await expect(page.getByTestId("bell-approve")).toHaveCount(0);
    await expect(page.getByTestId("bell-decline-all")).toHaveCount(0);
    await expect(page.getByTestId("bell-review-all")).toHaveCount(0);
  });

  test("owner: a Youth join is answered with Let in from the bell", async ({ page }) => {
    await signIn(page, OWNER);
    await mockInbox(page);
    const decided: unknown[] = [];
    await page.route("**/api/session-approvals", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          approvals: decided.length
            ? []
            : [
                {
                  id: "ap-1",
                  status: "pending",
                  requester_name: "Placeholder",
                  ceiling: "PG-13",
                  title: "Example Film",
                  content_rating: "R",
                  title_above: true,
                },
              ],
        }),
      });
    });
    await page.route("**/api/session-approvals/*", async (route) => {
      decided.push(route.request().postDataJSON());
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });
    await page.goto("/explore");
    await page.getByTestId("topbar-inbox-button").click();
    await page.getByTestId("bell-tab-needs-you").click();
    await expect(page.getByTestId("bell-knock-ap-1")).toContainText("Placeholder");
    await page.getByTestId("bell-let-in").click();
    await expect.poll(() => decided.length).toBe(1);
    expect(decided[0]).toEqual({ decision: "approve" });
    await expect(page.getByTestId("bell-knock-ap-1")).toHaveCount(0);
  });

  test("pinned household message renders at top of For you, avoids duplicates, and stays after banner close", async ({
    page,
  }) => {
    const nowSec = Math.floor(Date.now() / 1000);
    let liveMessages = [
      {
        id: "msg-1",
        notification_id: "n-msg-1",
        body: "Movie night moves to Saturday this week. Popcorn is on me.",
        from_name: "Owner",
        created_at: nowSec - 7200,
        expires_at: nowSec + 86400 * 7,
        read: false,
        banner: true,
      },
    ];
    await signIn(page, MEMBER);
    await mockInbox(page);
    // Override notifications so the household-message inbox row is also returned
    // (matching the real server), verifying it is pinned once and not duplicated.
    await page.route("**/api/notifications?**", async (route) => {
      const items = [
        {
          id: "n-msg-1",
          kind: "household-message",
          title: "From Owner",
          body: liveMessages[0]?.body ?? "",
          related_id: "msg-1",
          created_at: nowSec - 7200,
          read_at: null,
        },
        ...ITEMS.map((item) => ({ ...item, read_at: null })),
      ];
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, count: items.length, total: items.length, unread_count: 3, kinds: [] }),
      });
    });
    await page.route("**/api/household-messages", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: liveMessages }) });
    });
    await page.route("**/api/household-messages/*/dismiss", async (route) => {
      liveMessages = liveMessages.map((m) => ({ ...m, banner: false }));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ dismissed: true }) });
    });

    await page.goto("/explore");
    await expect(page.getByTestId("household-banner")).toBeVisible();
    await expect(page.getByTestId("topbar-inbox-badge")).toBeVisible();

    await page.getByTestId("topbar-inbox-button").click();
    const panel = page.getByTestId("bell-panel");
    const pinned = panel.getByTestId("bell-pinned-message");
    await expect(pinned).toHaveCount(1);
    await expect(pinned).toContainText("From Owner · pinned");
    await expect(pinned).toContainText("Movie night moves to Saturday this week. Popcorn is on me.");
    await expect(panel.getByTestId("bell-for-you").getByTestId("bell-item")).toHaveCount(1);
    await expect(panel.getByTestId("bell-tab-for-you")).toContainText("2");
    await expect(panel.getByTestId("bell-tab-needs-you")).toContainText("1");

    // Pinned card sits above the regular notification list.
    const pinnedBox = await pinned.boundingBox();
    const listBox = await panel.getByTestId("bell-for-you").boundingBox();
    expect(pinnedBox && listBox).toBeTruthy();
    expect(pinnedBox!.y + pinnedBox!.height).toBeLessThanOrEqual(listBox!.y + 2);

    // Closing the top banner removes the banner but keeps the pinned card in the bell.
    await page.getByTestId("household-banner-close").click();
    await expect(page.getByTestId("household-banner")).toHaveCount(0);
    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-pinned-message")).toHaveCount(1);
  });

  test("dismissing pinned household message syncs with banner and persists across reload", async ({ page }) => {
    const nowSec = Math.floor(Date.now() / 1000);
    let liveMessages = [
      {
        id: "msg-1",
        notification_id: "n-msg-1",
        body: "Server maintenance tonight at ten.",
        from_name: "Owner",
        created_at: nowSec - 1800,
        expires_at: nowSec + 86400 * 7,
        read: false,
        banner: true,
      },
    ];
    const dismissedUrls: string[] = [];
    const seenPayloads: unknown[] = [];

    await signIn(page, MEMBER);
    await mockInbox(page);
    await page.route("**/api/notifications?**", async (route) => {
      const items = liveMessages.map((m) => ({
        id: m.notification_id,
        kind: "household-message",
        title: `From ${m.from_name}`,
        body: m.body,
        related_id: m.id,
        created_at: m.created_at,
        read_at: null,
      }));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items, count: items.length, total: items.length, unread_count: items.length, kinds: [] }),
      });
    });
    await page.route("**/api/notifications/seen", async (route) => {
      const payload = route.request().postDataJSON();
      seenPayloads.push(payload);
      const ids = new Set<string>(Array.isArray(payload?.ids) ? payload.ids : []);
      liveMessages = liveMessages.filter((m) => !ids.has(m.notification_id));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ updated: ids.size }) });
    });
    await page.route("**/api/household-messages", async (route) => {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: liveMessages }) });
    });
    await page.route("**/api/household-messages/*/dismiss", async (route) => {
      dismissedUrls.push(route.request().url());
      liveMessages = liveMessages.map((m) => ({ ...m, banner: false }));
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ dismissed: true }) });
    });

    await page.goto("/explore");
    await expect(page.getByTestId("household-banner")).toBeVisible();
    await expect(page.getByTestId("topbar-inbox-badge")).toBeVisible();

    await page.getByTestId("topbar-inbox-button").click();
    const panel = page.getByTestId("bell-panel");
    await expect(panel.getByTestId("bell-pinned-message")).toHaveCount(1);
    await expect(panel.getByTestId("bell-empty")).toHaveCount(0);

    await panel.getByTestId("bell-pinned-message-dismiss").click();
    await expect(panel.getByTestId("bell-pinned-message")).toHaveCount(0);
    await expect(page.getByTestId("household-banner")).toHaveCount(0);
    await expect(panel.getByTestId("bell-empty")).toBeVisible();
    await expect(page.getByTestId("topbar-inbox-badge")).toHaveCount(0);

    await expect.poll(() => dismissedUrls.length).toBe(1);
    expect(dismissedUrls[0]).toContain("/api/household-messages/msg-1/dismiss");
    await expect.poll(() => seenPayloads.length).toBe(1);
    expect(seenPayloads[0]).toEqual({ ids: ["n-msg-1"] });

    // Reload: pinned message and banner stay gone.
    await page.reload();
    await expect(page.getByTestId("household-banner")).toHaveCount(0);
    await expect(page.getByTestId("topbar-inbox-badge")).toHaveCount(0);
    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-pinned-message")).toHaveCount(0);
    await expect(page.getByTestId("bell-empty")).toBeVisible();
  });

  for (const viewport of [
    { name: "desktop", size: DESKTOP },
    { name: "phone", size: PHONE },
  ]) {
    for (const theme of [
      { attr: "lights-down", pref: "lights_down" as const },
      { attr: "lights-up", pref: "lights_up" as const },
    ]) {
      test(`pinned message layout & axe WCAG 2 A/AA (${viewport.name}, ${theme.attr})`, async ({ page }) => {
        const nowSec = Math.floor(Date.now() / 1000);
        await page.emulateMedia({ reducedMotion: "reduce" });
        await page.setViewportSize(viewport.size);
        await signIn(page, OWNER, { uiTheme: theme.pref });
        await mockInbox(page);
        await page.route("**/api/household-messages", async (route) => {
          await route.fulfill({
            status: 200,
            contentType: "application/json",
            body: JSON.stringify({
              items: [
                {
                  id: "msg-a11y",
                  notification_id: "n-a11y",
                  body: "Movie night moves to Saturday this week. Popcorn is on me, and we will start with a classic feature.",
                  from_name: "Owner",
                  created_at: nowSec - 7200,
                  expires_at: nowSec + 86400 * 7,
                  read: false,
                  banner: true,
                },
              ],
            }),
          });
        });

        await page.goto("/explore");
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
        await page.getByTestId("topbar-inbox-button").click();
        const panel = page.getByTestId("bell-panel");
        await expect(panel.getByTestId("bell-pinned-message")).toBeVisible();

        const overflow = await page.evaluate(() => {
          const panelEl = document.querySelector('[data-testid="bell-panel"]') as HTMLElement | null;
          return {
            doc: document.documentElement.scrollWidth - window.innerWidth,
            panel: panelEl ? panelEl.scrollWidth - panelEl.clientWidth : 0,
          };
        });
        expect(overflow.doc).toBeLessThanOrEqual(1);
        expect(overflow.panel).toBeLessThanOrEqual(1);

        const audit = await new AxeBuilder({ page })
          .include('[data-testid="bell-panel"]')
          .withTags(["wcag2a", "wcag2aa"])
          .analyze();
        expect(audit.violations, JSON.stringify(audit.violations, null, 2)).toEqual([]);
      });
    }
  }
});
