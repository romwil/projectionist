import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";
import { openAccountMenu } from "./fixtures/helpers";

// App shell (design/specs/app-shell.md): four labelled tabs, "Ask the curator",
// the Inbox bell and one account menu at 900px and wider; a phone top bar,
// bottom tabs and an account sheet below. The shell shows only when the
// profile's "New look" switch is on; these tests sign in with it on.

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

type Viewer = { id: string; display_name: string; role: string; is_youth?: boolean };

const OWNER: Viewer = { id: "owner-1", display_name: "Will", role: "owner" };
const MEMBER: Viewer = { id: "member-1", display_name: "Sam", role: "member" };
const GUEST: Viewer = { id: "guest-1", display_name: "Visitor", role: "guest" };
const YOUTH: Viewer = { id: "youth-1", display_name: "Kit", role: "member", is_youth: true };

async function signIn(page: Page, viewer: Viewer, { live = true } = {}) {
  await mockFeatures(page, {
    multi_user_enabled: true,
    live_channels_enabled: live,
    live_channels_ready: live,
  });
  if (live) await mockLiveChannelsHousehold(page);
  await mockAuthUser(page, { ...viewer });
}

async function focusedTestId(page: Page) {
  return page.evaluate(() => document.activeElement?.getAttribute("data-testid") || "");
}

test.describe("App shell", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("desktop bar: tabs, Ask, bell and avatar in that tab order", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/explore");

    const tabs = page.getByTestId("app-topbar-peers").getByRole("link");
    await expect(tabs).toHaveText(["Explore", "Live", "Library", "Search", "Chat"]);
    await expect(page.getByTestId("topbar-explore-link")).toHaveAttribute("aria-current", "page");
    await expect(page.getByTestId("topbar-ask-link")).toHaveText(/Ask the curator/);
    await expect(page.getByTestId("app-nav-toggle")).toHaveCount(0);
    await expect(page.getByTestId("primary-bottom-nav")).toBeHidden();

    await page.getByTestId("projectionist-brand").focus();
    const order = [await focusedTestId(page)];
    for (let i = 0; i < 8; i += 1) {
      await page.keyboard.press("Tab");
      order.push(await focusedTestId(page));
    }
    expect(order).toEqual([
      "projectionist-brand",
      "topbar-explore-link",
      "topbar-live-link",
      "topbar-library-link",
      "topbar-search-link",
      "topbar-chat-link",
      "topbar-ask-link",
      "topbar-inbox-button",
      "account-menu-button",
    ]);
  });

  test("account menu: Enter opens, arrows move, Esc returns focus to the avatar", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/explore");

    const button = page.getByTestId("account-menu-button");
    await expect(button).toHaveAttribute("aria-haspopup", "menu");
    await expect(button).toHaveAttribute("aria-expanded", "false");
    await button.focus();
    await page.keyboard.press("Enter");
    const menu = page.getByTestId("account-menu");
    await expect(menu).toBeVisible();
    await expect(button).toHaveAttribute("aria-expanded", "true");
    await expect(menu).toContainText("Will");
    await expect(menu).toContainText("Owner");

    expect(await focusedTestId(page)).toBe("account-menu-settings");
    await page.keyboard.press("ArrowDown");
    expect(await focusedTestId(page)).toBe("account-menu-admin");
    await page.keyboard.press("ArrowDown");
    expect(await focusedTestId(page)).toBe("account-menu-theme-down");
    await page.keyboard.press("ArrowUp");
    expect(await focusedTestId(page)).toBe("account-menu-admin");
    await page.keyboard.press("End");
    expect(await focusedTestId(page)).toBe("account-menu-signout");
    await page.keyboard.press("ArrowDown");
    expect(await focusedTestId(page)).toBe("account-menu-settings");

    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    expect(await focusedTestId(page)).toBe("account-menu-button");

    // A click outside closes it too.
    await openAccountMenu(page);
    await page.mouse.click(700, 600);
    await expect(menu).toHaveCount(0);
  });

  test("owner sees Admin; member, guest and youth don't", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/explore");
    let menu = await openAccountMenu(page);
    await expect(menu.getByRole("menuitem")).toHaveText([
      "settingsProfile & settings",
      "admin_panel_settingsAdmin",
      "Help",
      "Privacy",
      "About Projectionist",
      "Sign out",
    ]);
    await menu.getByTestId("account-menu-admin").click();
    await expect(page).toHaveURL(/\/admin/);

    for (const viewer of [MEMBER, GUEST, YOUTH]) {
      await page.unrouteAll({ behavior: "ignoreErrors" });
      await mockCuratorApis(page);
      await signIn(page, viewer);
      await page.goto("/explore");
      menu = await openAccountMenu(page);
      await expect(menu.getByTestId("account-menu-admin"), viewer.display_name).toHaveCount(0);
      await expect(menu.getByTestId("account-menu-settings")).toBeVisible();
    }
  });

  test("youth: Browse and Ask labels, Help only, no Privacy or About", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, YOUTH);
    await page.goto("/explore");
    await expect(page.getByTestId("topbar-explore-link")).toHaveText("Browse");
    await expect(page.getByTestId("topbar-ask-link")).toHaveText(/^\s*auto_awesome\s*Ask\s*$/);
    const menu = await openAccountMenu(page);
    await expect(menu.getByTestId("account-menu-help")).toBeVisible();
    await expect(menu.getByTestId("account-menu-privacy")).toHaveCount(0);
    await expect(menu.getByTestId("account-menu-about")).toHaveCount(0);

    await page.setViewportSize(PHONE);
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("bottom-nav-explore")).toContainText("Browse");
    await expect(page.getByTestId("bottom-nav-chat")).toContainText("Ask");
  });

  test("Live is hidden when there are no channels", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, MEMBER, { live: false });
    await page.goto("/explore");
    await expect(page.getByTestId("app-topbar-peers").getByRole("link")).toHaveText([
      "Explore",
      "Library",
      "Search",
      "Chat",
    ]);
    await expect(page.getByTestId("topbar-live-link")).toHaveCount(0);
  });

  test("Ask shows its active state on /chat", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
    await expect(page.getByTestId("topbar-ask-link")).toHaveAttribute("aria-current", "page");
    await expect(page.getByTestId("topbar-ask-link")).toHaveClass(/is-active/);
  });

  test("bell shows a dot and says the unread count", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.route("**/api/notifications**", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], count: 0, total: 3, unread_count: 3, kinds: [] }),
      });
    });
    await page.goto("/explore");
    const bell = page.getByTestId("topbar-inbox-button");
    await expect(bell).toHaveAttribute("aria-label", "Inbox, 3 unread");
    await expect(page.getByTestId("topbar-inbox-badge")).toBeVisible();
  });

  test("phone: top bar, five bottom tabs, and the account menu as a sheet", async ({ page }) => {
    await page.setViewportSize(PHONE);
    await signIn(page, OWNER);
    await page.goto("/explore");

    await expect(page.getByTestId("app-topbar-peers")).toBeHidden();
    await expect(page.getByTestId("topbar-ask-link")).toBeHidden();
    await expect(page.getByTestId("topbar-inbox-button")).toBeVisible();
    const bottom = page.getByTestId("primary-bottom-nav");
    await expect(bottom.getByRole("link")).toHaveText([
      /Explore/,
      /Live/,
      /Library/,
      /Search/,
      /Ask/,
    ]);
    await expect(page.getByTestId("bottom-nav-explore")).toHaveAttribute("aria-current", "page");
    for (const tab of await bottom.getByRole("link").all()) {
      const box = await tab.boundingBox();
      expect(box!.height).toBeGreaterThanOrEqual(44);
    }

    const menu = await openAccountMenu(page);
    await expect(page.getByTestId("account-menu-layer")).toBeVisible();
    const box = await menu.boundingBox();
    expect(Math.round(box!.y + box!.height)).toBe(PHONE.height);
    expect(Math.round(box!.width)).toBe(PHONE.width);

    // Focus stays inside the sheet; Escape closes it and returns to the avatar.
    expect(await focusedTestId(page)).toBe("account-menu-settings");
    await page.keyboard.press("Tab");
    const inside = await page.evaluate(() =>
      Boolean(document.activeElement?.closest("[data-testid='account-menu']")),
    );
    expect(inside).toBe(true);
    await page.keyboard.press("Escape");
    await expect(menu).toHaveCount(0);
    expect(await focusedTestId(page)).toBe("account-menu-button");

    // The backdrop closes it.
    await openAccountMenu(page);
    await page.getByTestId("account-menu-backdrop").click({ position: { x: 20, y: 20 } });
    await expect(page.getByTestId("account-menu")).toHaveCount(0);

    // So does a downward swipe.
    await openAccountMenu(page);
    await page.getByTestId("account-menu").dispatchEvent("touchstart", {
      touches: [{ identifier: 1, clientX: 195, clientY: 500 }],
    });
    await page.getByTestId("account-menu").dispatchEvent("touchend", {
      changedTouches: [{ identifier: 1, clientX: 195, clientY: 620 }],
    });
    await expect(page.getByTestId("account-menu")).toHaveCount(0);
  });

  test("account menu open has no serious or critical axe violations", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await signIn(page, OWNER);
    await page.goto("/explore");
    await openAccountMenu(page);
    const results = await new AxeBuilder({ page })
      .include("[data-testid='primary-topbar']")
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(serious, JSON.stringify(serious.map((v) => [v.id, v.nodes.map((n) => n.target)]), null, 2)).toEqual([]);
  });
});

