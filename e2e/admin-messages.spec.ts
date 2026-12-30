import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

// Admin → Household → Messages composer (design/boards/settings-admin/admin-messages,
// design/specs/system.md §3).

const NOW = Math.floor(Date.now() / 1000);

const MEMBERS = [
  { id: "owner-1", display_name: "Owner", role: "owner", is_youth: false, disabled: false },
  { id: "adult-1", display_name: "Member A", role: "member", is_youth: false, disabled: false },
  { id: "adult-2", display_name: "Member B", role: "member", is_youth: false, disabled: false },
  { id: "youth-1", display_name: "Young Member", role: "member", is_youth: true, disabled: false },
  { id: "gone-1", display_name: "Inactive Member", role: "member", is_youth: false, disabled: true },
];

type MockSentMessage = {
  id: string;
  body: string;
  from_user_id: string;
  audience: "everyone" | "adults" | "members";
  member_ids: string[];
  banner: boolean;
  email: boolean;
  push: boolean;
  created_at: number;
  expires_at: number;
  withdrawn_at: number | null;
  recipients: number;
  read_count: number;
  status: "live" | "expired" | "withdrawn";
};

function initialHistory(): MockSentMessage[] {
  return [
    {
      id: "msg-live",
      body: "Live has a new channel tonight.",
      from_user_id: "owner-1",
      audience: "everyone",
      member_ids: [],
      banner: true,
      email: false,
      push: false,
      created_at: NOW - 3600,
      expires_at: NOW + 6 * 86400,
      withdrawn_at: null,
      recipients: 2,
      read_count: 1,
      status: "live",
    },
    {
      id: "msg-withdrawn",
      body: "Server restart finished early.",
      from_user_id: "owner-1",
      audience: "adults",
      member_ids: [],
      banner: true,
      email: true,
      push: false,
      created_at: NOW - 5 * 86400,
      expires_at: NOW + 2 * 86400,
      withdrawn_at: NOW - 4 * 86400,
      recipients: 2,
      read_count: 2,
      status: "withdrawn",
    },
  ];
}

async function setupAdminMessages(
  page: Page,
  options?: { uiTheme?: "lights_down" | "lights_up" },
) {
  let history = initialHistory();
  const sentPayloads: Record<string, unknown>[] = [];
  const withdrawnIds: string[] = [];
  const uiThemeField = options?.uiTheme ? { ui_theme: options.uiTheme } : {};

  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    body.features = { ...(body.features || {}), multi_user_enabled: true };
    return route.fulfill({ response, json: body });
  });

  await page.route("**/api/features", async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    body.features = { ...(body.features || {}), multi_user_enabled: true };
    body.user = {
      ...(body.user || {}),
      id: "owner-1",
      role: "owner",
      display_name: "Owner",
      ...uiThemeField,
    };
    return route.fulfill({ response, json: body });
  });

  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      json: {
        authenticated: true,
        user: {
          id: "owner-1",
          role: "owner",
          display_name: "Owner",
          ...uiThemeField,
        },
      },
    }),
  );

  await page.route("**/api/users", (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ json: { items: MEMBERS, count: MEMBERS.length } })
      : route.fallback(),
  );

  await page.route("**/api/household-messages", (route) =>
    route.fulfill({ json: { items: [] } }),
  );

  await page.route("**/api/admin/household-messages", async (route) => {
    if (route.request().method() === "GET") {
      return route.fulfill({ json: { items: history } });
    }
    if (route.request().method() === "POST") {
      const payload = route.request().postDataJSON() as Record<string, unknown>;
      sentPayloads.push(payload);
      const audience = (payload.audience as "everyone" | "adults" | "members") || "everyone";
      const memberIds = Array.isArray(payload.member_ids)
        ? payload.member_ids.map((v) => String(v))
        : [];
      const recipients = audience === "members" ? memberIds.length : 2;
      const days = Number(payload.days || 7);
      const created: MockSentMessage = {
        id: `msg-new-${sentPayloads.length}`,
        body: String(payload.body || ""),
        from_user_id: "owner-1",
        audience,
        member_ids: memberIds,
        banner: payload.banner !== false,
        email: Boolean(payload.email),
        push: Boolean(payload.push),
        created_at: NOW,
        expires_at: NOW + days * 86400,
        withdrawn_at: null,
        recipients,
        read_count: 0,
        status: "live",
      };
      history = [created, ...history];
      return route.fulfill({ json: { message: created } });
    }
    return route.fallback();
  });

  await page.route("**/api/admin/household-messages/*/withdraw", async (route) => {
    const url = route.request().url();
    const match = url.match(/\/api\/admin\/household-messages\/([^/]+)\/withdraw/);
    const id = match ? decodeURIComponent(match[1]) : "";
    withdrawnIds.push(id);
    history = history.map((item) =>
      item.id === id ? { ...item, withdrawn_at: NOW, status: "withdrawn" } : item,
    );
    const updated = history.find((item) => item.id === id);
    return route.fulfill({ json: { message: updated } });
  });

  return { sentPayloads, withdrawnIds };
}

test.describe("Admin → Household → Messages", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("navigates from Household rail, updates live previews, saves draft, and sends a message", async ({
    page,
  }) => {
    const { sentPayloads } = await setupAdminMessages(page);
    await page.goto("/admin/people/members");
    await page.getByTestId("admin-nav-messages").click();
    await expect(page).toHaveURL(/\/admin\/people\/messages$/);

    await expect(page.getByRole("heading", { name: "Household messages", level: 1 })).toBeVisible();
    await expect(page.getByTestId("message-send-button")).toBeDisabled();
    await expect(page.getByTestId("message-send-button")).toContainText("Send to 2 people");

    // Type a message and verify live previews + character counter update.
    const note = "Movie night moves to Saturday this week.";
    await page.getByTestId("message-body-input").fill(note);
    await expect(page.getByTestId("message-char-count")).toContainText(`${note.length} of 280.`);
    await expect(page.getByTestId("message-preview-banner")).toContainText(`From Owner: ${note}`);
    await expect(page.getByTestId("message-preview-bell")).toContainText("FROM OWNER · PINNED");
    await expect(page.getByTestId("message-preview-bell")).toContainText(note);

    // Toggling Banner off updates the Banner preview.
    await page.getByTestId("message-channel-banner").click();
    await expect(page.getByTestId("message-preview-banner-off")).toBeVisible();
    await page.getByTestId("message-channel-banner").click();
    await expect(page.getByTestId("message-preview-banner")).toContainText(`From Owner: ${note}`);

    // Choose members lets the owner pick a Youth member explicitly by name.
    await page.getByTestId("message-audience-members").click();
    await expect(page.getByTestId("message-member-picker")).toBeVisible();
    await expect(page.getByTestId("message-send-button")).toBeDisabled();
    await page.getByTestId("message-member-youth-1").click();
    await expect(page.getByTestId("message-send-button")).toContainText("Send to 1 person");
    await expect(page.getByTestId("message-send-button")).toBeEnabled();

    // Save draft persists across reload.
    await page.getByTestId("message-channel-email").click();
    await page.getByTestId("message-days-select").selectOption("14");
    await page.getByTestId("message-save-draft").click();
    await expect(page.getByTestId("message-draft-toast")).toContainText("Draft saved");

    await page.reload();
    await expect(page.getByTestId("message-body-input")).toHaveValue(note);
    await expect(page.getByTestId("message-audience-members")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(page.getByTestId("message-member-youth-1")).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(page.getByTestId("message-days-select")).toHaveValue("14");

    // Send the message and verify payload, toast, cleared input, and history update.
    await page.getByTestId("message-send-button").click();
    await expect(page.getByTestId("message-sent-toast")).toContainText("Sent to 1 person");
    await expect(page.getByTestId("message-body-input")).toHaveValue("");
    expect(sentPayloads).toHaveLength(1);
    expect(sentPayloads[0]).toMatchObject({
      body: note,
      audience: "members",
      member_ids: ["youth-1"],
      banner: true,
      email: true,
      push: false,
      days: 14,
    });
    await expect(page.getByTestId("message-history-item-msg-new-1")).toContainText(note);
    await expect(page.getByTestId("message-status-msg-new-1")).toHaveText("Live");
  });

  test("withdraws a live message after confirming in ConfirmModal", async ({ page }) => {
    const { withdrawnIds } = await setupAdminMessages(page);
    await page.goto("/admin/messages");

    await expect(page.getByTestId("message-status-msg-live")).toHaveText("Live");
    await expect(page.getByTestId("message-status-msg-withdrawn")).toHaveText("Withdrawn");
    await expect(page.getByTestId("message-withdraw-msg-withdrawn")).toHaveCount(0);

    // Cancel leaves the message live.
    await page.getByTestId("message-withdraw-msg-live").click();
    await expect(page.getByTestId("confirm-modal")).toBeVisible();
    await page.getByTestId("confirm-modal-cancel").click();
    await expect(page.getByTestId("confirm-modal")).toHaveCount(0);
    expect(withdrawnIds).toEqual([]);

    // Confirm withdraws the message and updates status pill.
    await page.getByTestId("message-withdraw-msg-live").click();
    await page.getByTestId("confirm-modal-confirm").click();
    await expect(page.getByTestId("message-withdrawn-toast")).toContainText("Message withdrawn");
    expect(withdrawnIds).toEqual(["msg-live"]);
    await expect(page.getByTestId("message-status-msg-live")).toHaveText("Withdrawn");
    await expect(page.getByTestId("message-withdraw-msg-live")).toHaveCount(0);
  });

  test("stacks cleanly on phone viewports with no horizontal overflow", async ({ page }) => {
    await setupAdminMessages(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/admin/messages");

    await expect(page.getByTestId("message-composer")).toBeVisible();
    await expect(page.getByTestId("message-preview-banner")).toBeVisible();
    await expect(page.getByTestId("message-history")).toBeVisible();

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(1);

    const composerBox = await page.getByTestId("message-composer").boundingBox();
    const previewBox = await page.getByTestId("message-preview-banner").boundingBox();
    expect(composerBox && previewBox).toBeTruthy();
    expect(previewBox!.y).toBeGreaterThan(composerBox!.y + composerBox!.height - 4);
  });

  for (const theme of [
    { attr: "lights-down", pref: "lights_down" as const },
    { attr: "lights-up", pref: "lights_up" as const },
  ]) {
    test(`passes axe-core in ${theme.attr}`, async ({ page }) => {
      await page.emulateMedia({ reducedMotion: "reduce" });
      await setupAdminMessages(page, { uiTheme: theme.pref });
      await page.goto("/admin/messages");
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme.attr);
      await page.getByTestId("message-body-input").fill("Popcorn is on me this weekend.");
      await page.getByTestId("message-audience-members").click();

      const audit = await new AxeBuilder({ page })
        .include('[data-testid="admin-messages-page"]')
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(audit.violations, JSON.stringify(audit.violations, null, 2)).toEqual([]);
    });
  }
});
