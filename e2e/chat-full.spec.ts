import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// Ask the curator, full page (design/boards/more/chat-full.html, 11j):
// 3-column desktop layout (threads rail | conversation + bottom composer | curator sidebar),
// thread switching + inline rename + delete confirm, inline poster picks, structured action
// chips with follow-up links, suggestion chips, shared continuity with CuratorPanel,
// 390 px phone drawer with zero horizontal overflow, axe-core WCAG 2 A/AA in Lights Down & Lights Up.

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

const OWNER = {
  id: "owner-1",
  display_name: "Alex",
  role: "owner",
  curator_id: "curator-warm",
};

type MockThread = {
  id: string;
  session_id: string;
  title: string;
  thread_title: string;
  updated_at: number;
  preview: string;
};

type MockMessage = {
  id: string;
  role: "user" | "assistant";
  content?: string;
  blocks?: Array<Record<string, unknown>>;
  actions?: Array<Record<string, unknown>>;
};

function sseBody(events: Array<{ event: string; data: Record<string, unknown> }>) {
  return (
    events
      .map((entry) => `event: ${entry.event}\ndata: ${JSON.stringify(entry.data)}\n\n`)
      .join("") + "\n"
  );
}

async function setupChatFullEnv(
  page: Page,
  options: {
    theme?: "lights_down" | "lights_up";
    weekendReply?: string;
  } = {},
) {
  const { theme = "lights_down" } = options;
  const nowSec = Math.floor(Date.now() / 1000);

  const threads: MockThread[] = [
    {
      id: "thread-rainy",
      session_id: "thread-rainy",
      title: "Rainy Friday picks",
      thread_title: "Rainy Friday picks",
      updated_at: nowSec - 120,
      preview: "Three short thrillers under two hours.",
    },
    {
      id: "thread-weekend",
      session_id: "thread-weekend",
      title: "Weekend comedy ideas",
      thread_title: "Weekend comedy ideas",
      updated_at: nowSec - 86400 * 2,
      preview: "A bright caper set by the harbor.",
    },
  ];

  const historyByThread: Record<string, MockMessage[]> = {
    "thread-rainy": [
      {
        id: "m-1",
        role: "user",
        blocks: [{ type: "text", content: "Something smart under two hours for a rainy night." }],
      },
      {
        id: "m-2",
        role: "assistant",
        blocks: [
          {
            type: "text",
            content: "Here are two sharp options already sitting in your library.",
          },
          { type: "sources", items: [{ title: "Example Film", url: "https://en.wikipedia.org/wiki/Example_Film", license: "CC BY-SA 4.0" }] },
          {
            type: "title_cards",
            items: [
              {
                rating_key: "rk-401",
                tmdb_id: 401,
                media_type: "movie",
                title: "Lantern Harbor",
                year: 1998,
                runtime_minutes: 102,
                genres: ["Mystery", "Drama"],
                reason: "Tight two-hander with steady pace and a crisp finish.",
              },
              {
                rating_key: "rk-402",
                tmdb_id: 402,
                media_type: "movie",
                title: "Paper Compass",
                year: 2016,
                runtime_minutes: 96,
                genres: ["Thriller"],
                reason: "Clever puzzle box that wraps neatly before midnight.",
              },
            ],
          },
        ],
        actions: [
          {
            type: "add_to_watchlist",
            status: "ok",
            label: "Added Lantern Harbor to Watchlist",
            target: {
              type: "list",
              id: "watchlist",
              label: "Open list",
              url: "/lists?tab=watchlist",
            },
          },
        ],
      },
    ],
    "thread-weekend": [
      {
        id: "m-w1",
        role: "user",
        blocks: [{ type: "text", content: "Need a light weekend comedy." }],
      },
      {
        id: "m-w2",
        role: "assistant",
        blocks: [
          {
            type: "text",
            content: options.weekendReply ?? "Start with Harbor Express — upbeat, quick, and easy to drop into.",
          },
        ],
      },
    ],
  };

  const sentRequests: Array<{ session_id: string; message: string }> = [];
  const renameRequests: Array<{ id: string; title: string }> = [];
  const deleteRequests: string[] = [];

  await mockFeatures(page, {
    multi_user_enabled: true,
    live_channels_enabled: false,
    live_channels_ready: false,
  });

  await mockAuthUser(page, {
    ...OWNER,
    ui_theme: theme,
  } as never);

  const adaCurator = {
    id: "curator-warm",
    name: "Ada",
    preset_name: "Warm Midnight",
    tagline: "Warm midnight programmer",
    personality: "Knows your library, tastes, and rooms without making a fuss.",
    voice: "Direct and calm",
    sample_note: "Try something brisk with a sharp ending.",
    youth_friendly: true,
    avatar: "A",
    avatar_key: "ada",
    accent_tone: "amber",
  };

  await page.route("**/api/curators", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        default_curator_id: "curator-warm",
        default_youth_curator_id: "curator-warm",
        curators: [adaCurator],
      }),
    }),
  );

  await page.route("**/api/me/curator", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        curator_id: "curator-warm",
        curator: adaCurator,
        curators: [adaCurator],
      }),
    }),
  );

  await page.route("**/api/persona", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        curator_name: "Ada",
        tagline: "Warm midnight programmer",
      }),
    }),
  );

  await page.route("**/api/personas", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        default_persona_id: "curator-warm",
        personas: [
          {
            id: "curator-warm",
            name: "Ada",
            tagline: "Warm midnight programmer",
            is_default: true,
          },
        ],
      }),
    }),
  );

  await page.route("**/api/chat/threads**", async (route) => {
    const req = route.request();
    const method = req.method();
    const url = new URL(req.url());
    const messagesMatch = url.pathname.match(/\/api\/chat\/threads\/([^/]+)\/messages$/);
    const threadMatch = url.pathname.match(/\/api\/chat\/threads\/([^/]+)$/);

    if (method === "GET" && messagesMatch) {
      const sid = decodeURIComponent(messagesMatch[1]);
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: sid,
          messages: historyByThread[sid] || [],
          thread: threads.find((t) => t.id === sid) || null,
        }),
      });
    }

    if (method === "GET" && !threadMatch && !messagesMatch) {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(threads),
      });
    }

    if (method === "POST" && !threadMatch && !messagesMatch) {
      const id = `thread-new-${threads.length + 1}`;
      const created: MockThread = {
        id,
        session_id: id,
        title: "New conversation",
        thread_title: "New conversation",
        updated_at: Math.floor(Date.now() / 1000),
        preview: "",
      };
      threads.unshift(created);
      historyByThread[id] = [];
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(created),
      });
    }

    if (method === "PATCH" && threadMatch) {
      const tid = decodeURIComponent(threadMatch[1]);
      const body = (req.postDataJSON() || {}) as { title?: string; thread_title?: string };
      const nextTitle = String(body.title || body.thread_title || "").trim();
      renameRequests.push({ id: tid, title: nextTitle });
      const target = threads.find((t) => t.id === tid);
      if (target) {
        target.title = nextTitle;
        target.thread_title = nextTitle;
        target.updated_at = Math.floor(Date.now() / 1000);
      }
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(
          target || { id: tid, session_id: tid, title: nextTitle, thread_title: nextTitle },
        ),
      });
    }

    if (method === "DELETE" && threadMatch) {
      const tid = decodeURIComponent(threadMatch[1]);
      deleteRequests.push(tid);
      const idx = threads.findIndex((t) => t.id === tid);
      if (idx >= 0) threads.splice(idx, 1);
      delete historyByThread[tid];
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ deleted: true }),
      });
    }

    return route.continue();
  });

  await page.route("**/api/chat/stream", async (route) => {
    const body = (route.request().postDataJSON() || {}) as {
      session_id?: string;
      message?: string;
    };
    const sid = String(body.session_id || threads[0]?.id || "thread-rainy");
    const prompt = String(body.message || "");
    sentRequests.push({ session_id: sid, message: prompt });

    const replyText = prompt.toLowerCase().includes("living room")
      ? "Started Lantern Harbor in the Living room."
      : `Queued a fresh pick for "${prompt}".`;

    const actions = prompt.toLowerCase().includes("living room")
      ? [
          {
            type: "play_room",
            status: "ok",
            label: "Playing in Living room",
            target: {
              type: "remote",
              label: "Open remote",
              url: "/remote",
            },
          },
        ]
      : [
          {
            type: "add_to_watchlist",
            status: "ok",
            label: "Added Midnight Pier to Watchlist",
            target: {
              type: "list",
              id: "watchlist",
              label: "Open list",
              url: "/lists?tab=watchlist",
            },
          },
        ];

    const blocks = [
      { type: "text", content: replyText },
      {
        type: "title_cards",
        items: [
          {
            rating_key: "rk-505",
            tmdb_id: 505,
            media_type: "movie",
            title: "Midnight Pier",
            year: 2004,
            runtime_minutes: 98,
            genres: ["Mystery"],
            reason: "Atmospheric coastal mystery with a brisk pace.",
          },
        ],
      },
    ];

    if (!historyByThread[sid]) historyByThread[sid] = [];
    historyByThread[sid].push(
      { id: `u-${Date.now()}`, role: "user", blocks: [{ type: "text", content: prompt }] },
      { id: `a-${Date.now() + 1}`, role: "assistant", blocks, actions },
    );

    const existing = threads.find((t) => t.id === sid);
    if (!existing) {
      threads.unshift({
        id: sid,
        session_id: sid,
        title: prompt.slice(0, 48),
        thread_title: prompt.slice(0, 48),
        updated_at: Math.floor(Date.now() / 1000),
        preview: replyText,
      });
    } else if (existing.title === "New conversation") {
      existing.title = prompt.slice(0, 48);
      existing.thread_title = existing.title;
    }

    return route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sseBody([
        { event: "token", data: { text: replyText } },
        {
          event: "done",
          data: {
            session_id: sid,
            message_id: `asst-${Date.now()}`,
            blocks,
            actions,
            ...(prompt.toLowerCase().includes("collection")
              ? {
                  pending_tokens: [
                    { token: "tok-collection", action: "create_plex_collection" },
                  ],
                }
              : {}),
            message: {
              id: `asst-${Date.now()}`,
              role: "assistant",
              blocks,
              actions,
            },
          },
        },
      ]),
    });
  });

  return { threads, historyByThread, sentRequests, renameRequests, deleteRequests };
}

test.describe("Ask the curator, full page (chat-full)", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("desktop 1440×900: 3-column layout, inline picks, action chip, rename, delete, send & suggestion chips", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    const state = await setupChatFullEnv(page);
    await page.goto("/chat");

    await expect(page.getByTestId("chat-full-layout")).toBeVisible();

    // Verify 3 distinct horizontal columns at 1440×900.
    const leftRail = page.getByTestId("chat-threads-column");
    const mainCol = page.getByTestId("chat-conversation-column");
    const mainChat = page.getByTestId("chat-transcript");
    const rightRail = page.getByTestId("chat-curator-column");
    await expect(leftRail).toBeVisible();
    await expect(mainCol).toBeVisible();
    await expect(rightRail).toBeVisible();

    const leftBox = await leftRail.boundingBox();
    const mainBox = await mainCol.boundingBox();
    const rightBox = await rightRail.boundingBox();
    expect(leftBox && mainBox && rightBox).toBeTruthy();
    expect(leftBox!.x + leftBox!.width).toBeLessThanOrEqual(mainBox!.x + 2);
    expect(mainBox!.x + mainBox!.width).toBeLessThanOrEqual(rightBox!.x + 2);

    // Curator sidebar shows member's selected curator + link to /settings/curator.
    await expect(page.getByTestId("chat-curator-name")).toContainText("Ada");
    await expect(page.getByTestId("chat-curator-tagline")).toContainText(
      "Warm midnight programmer",
    );
    await expect(page.getByTestId("chat-curator-settings-link")).toHaveAttribute(
      "href",
      "/settings/curator",
    );

    // Inline poster picks + structured action chip with follow-up link.
    const picks = page.getByTestId("chat-inline-pick");
    await expect(picks).toHaveCount(2);
    await expect(picks.first()).toContainText("Lantern Harbor");
    await expect(page.getByTestId("answer-sources")).toContainText("Example Film");
    await expect(picks.first()).toContainText("Tight two-hander");

    const actionChip = page.getByTestId("chat-action-chip").first();
    await expect(actionChip).toContainText("Added Lantern Harbor to Watchlist");
    const actionLink = actionChip.getByTestId("chat-action-link");
    await expect(actionLink).toHaveText("Open list");
    await expect(actionLink).toHaveAttribute("href", "/lists?tab=watchlist");

    // Thread switching loads the second thread.
    const weekendRow = page.locator('[data-testid="chat-thread-item"][data-thread-id="thread-weekend"]');
    await weekendRow.locator(".cf-thread-select").click();
    await expect(mainChat).toContainText("Start with Harbor Express");

    // Inline rename updates the thread title via PATCH.
    await weekendRow.getByTestId("chat-thread-rename").click();
    const renameInput = page.getByTestId("chat-thread-rename-input");
    await expect(renameInput).toBeVisible();
    await renameInput.fill("Harbor comedies");
    await page.getByTestId("chat-thread-rename-save").click();
    await expect(weekendRow).toContainText("Harbor comedies");
    expect(state.renameRequests).toEqual([{ id: "thread-weekend", title: "Harbor comedies" }]);

    // Send a message from the pinned composer and render structured room-play action chip.
    const composer = page.getByTestId("composer-input");
    await composer.fill("Play Lantern Harbor in the Living room");
    await page.getByTestId("chat-send-btn").click();

    await expect(mainChat).toContainText("Started Lantern Harbor in the Living room.");
    const remoteChip = page
      .getByTestId("chat-action-chip")
      .filter({ hasText: "Playing in Living room" });
    await expect(remoteChip).toBeVisible();
    await expect(remoteChip.getByTestId("chat-action-link")).toHaveAttribute("href", "/remote");

    // Clicking a suggestion chip sends that prompt immediately.
    await page.getByTestId("chat-suggestion-chip").first().click();
    await expect(mainChat).toContainText('Queued a fresh pick for "');
    expect(state.sentRequests.length).toBe(2);

    // Delete thread uses the 11g danger confirm dialog.
    await weekendRow.getByTestId("chat-thread-delete").click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Delete" }).click();
    await expect(weekendRow).toHaveCount(0);
    expect(state.deleteRequests).toContain("thread-weekend");
  });

  test("curator replies render Markdown and offer Copy, Save and Continue when cut short", async ({
    page,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.setViewportSize(DESKTOP);
    const state = await setupChatFullEnv(page);
    state.historyByThread["thread-rainy"].push({
      id: "m-md",
      role: "assistant",
      blocks: [
        {
          type: "text",
          content: "## Module 1: Origins\n\n**Title A** sets the tone.\n\n---\n\nNext comes",
          truncated: true,
        },
      ],
    });
    const savedPosts: unknown[] = [];
    await page.route("**/api/saved-library", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      savedPosts.push(route.request().postDataJSON());
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ id: "saved-1", name: "Curator response" }),
      });
    });

    await page.goto("/chat");
    const reply = page.getByTestId("chat-message-curator").last();
    await expect(reply.getByRole("heading", { name: "Module 1: Origins" })).toBeVisible();
    await expect(reply.locator("strong", { hasText: "Title A" })).toBeVisible();
    await expect(reply).not.toContainText("##");
    await expect(reply).not.toContainText("**");

    await reply.getByTestId("curator-reply-copy").click();
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    expect(copied).toContain("Module 1: Origins");

    await reply.getByRole("button", { name: "Save, share, print, or export" }).click();
    await page.getByRole("menu").getByRole("button", { name: "Save to library" }).click();
    await expect.poll(() => savedPosts.length).toBe(1);
    expect(savedPosts[0]).toMatchObject({ source_message_id: "m-md" });

    await expect(reply.getByTestId("curator-reply-truncated")).toBeVisible();
    await reply.getByTestId("curator-reply-continue").click();
    await expect.poll(() => state.sentRequests.map((r) => r.message)).toContain(
      "Please continue exactly where you left off.",
    );
    await expect(page.getByTestId("chat-saved-link")).toHaveAttribute("href", "/library/saved");
  });

  test("a reply that proposes an action shows a Confirm card that confirms it", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    await setupChatFullEnv(page);
    const confirms: unknown[] = [];
    await page.route("**/api/actions/confirm", async (route) => {
      confirms.push(route.request().postDataJSON());
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ status: "ok" }),
      });
    });

    await page.goto("/chat");
    await page.getByTestId("composer-input").fill("Make a cooking collection");
    await page.getByTestId("composer-input").press("Enter");

    const card = page.getByTestId("curator-pending-actions");
    await expect(card).toBeVisible();
    await card.getByTestId("curator-pending-confirm").click();
    await expect.poll(() => confirms).toEqual([{ token: "tok-collection", confirmed: true }]);
    await expect(card.getByTestId("curator-pending-result")).toHaveText("Confirmed 1 action.");
  });

  test("tapping inline chat picks opens library and TMDB-only title pages; id-less pick is non-clickable", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    const state = await setupChatFullEnv(page);
    // Replace the rainy thread's cards with a library movie, a TMDB-only show, and an id-less pick.
    state.historyByThread["thread-rainy"][1].blocks = [
      {
        type: "text",
        content: "Here are picks from your library and beyond.",
      },
      {
        type: "title_cards",
        items: [
          {
            rating_key: "rk-401",
            tmdb_id: 401,
            media_type: "movie",
            in_library: true,
            title: "Lantern Harbor",
            year: 1998,
            reason: "Tight two-hander in your library.",
          },
          {
            tmdb_id: 901,
            media_type: "show",
            in_library: false,
            title: "Northern Beacon",
            year: 2021,
            reason: "Not in your library yet.",
          },
          {
            title: "Unlinked Sketch",
            year: 1999,
            reason: "Missing ids.",
          },
        ],
      },
    ];

    await page.route("**/api/title/movie/401**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "movie",
          title: "Lantern Harbor",
          year: 1998,
          tmdb_id: 401,
          rating_key: "rk-401",
          in_library: true,
          runtime_minutes: 102,
          genres: ["Mystery"],
          overview: "A quiet harbor mystery.",
        }),
      }),
    );

    await page.route("**/api/title/show/901**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          media_type: "show",
          title: "Northern Beacon",
          year: 2021,
          tmdb_id: 901,
          in_library: false,
          genres: ["Drama"],
          overview: "Coastal drama not yet in the library.",
        }),
      }),
    );

    await page.goto("/chat");
    const picks = page.getByTestId("chat-inline-pick");
    await expect(picks).toHaveCount(3);

    // Library movie & catalog show picks keep semantic hrefs and open the mini detail drawer in place
    await expect(picks.nth(0)).toHaveAttribute("href", "/title/movie/401?rec=chat%3Am-2");
    await expect(picks.nth(1)).toHaveAttribute("href", "/title/show/901?rec=chat%3Am-2");
    // Id-less pick is rendered as a non-clickable div (no href)
    await expect(picks.nth(2)).not.toHaveAttribute("href");
    await expect(picks.nth(2)).toHaveClass(/is-unlinked/);

    await picks.nth(0).click();
    const drawer = page.getByTestId("title-detail-drawer");
    await expect(drawer).toBeVisible();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(drawer.getByRole("heading", { name: "Lantern Harbor" })).toBeVisible();

    // Close the mini detail drawer and tap the TMDB-only show pick
    await page.keyboard.press("Escape");
    await expect(drawer).toBeHidden();
    await page.getByTestId("chat-inline-pick").nth(1).click();
    await expect(drawer).toBeVisible();
    await expect(page).toHaveURL(/\/chat$/);
    await expect(drawer.getByRole("heading", { name: "Northern Beacon" })).toBeVisible();
  });

  test("shared thread continuity between CuratorPanel and full-page /chat", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await setupChatFullEnv(page);

    // Seed active session to thread-weekend, open Explore, open CuratorPanel.
    await page.addInitScript(() => {
      window.localStorage.setItem("curatorx_session", "thread-weekend");
    });

    await page.goto("/explore");
    await page.getByTestId("topbar-ask-link").click();
    const panel = page.getByTestId("curator-panel");
    await expect(panel).toBeVisible();
    await expect(panel).toContainText("Start with Harbor Express");

    // Send a message inside CuratorPanel, then click "Open full chat".
    await page.getByTestId("curator-panel-input").fill("Play Lantern Harbor in the Living room");
    await page.getByTestId("curator-panel-send").click();
    await expect(panel).toContainText("Started Lantern Harbor in the Living room.");

    await page.getByTestId("curator-panel-open-full").click();
    await expect(page).toHaveURL(/\/chat\?thread=thread-weekend/);
    await expect(page.getByTestId("chat-full-layout")).toBeVisible();
    await expect(page.getByTestId("chat-transcript")).toContainText(
      "Started Lantern Harbor in the Living room.",
    );
    const weekendRow = page.locator('[data-testid="chat-thread-item"][data-thread-id="thread-weekend"]');
    await expect(weekendRow).toHaveClass(/is-active/);
  });

  test("phone 390×844: drawer switcher works and zero horizontal overflow", async ({ page }) => {
    await page.setViewportSize(PHONE);
    await setupChatFullEnv(page);
    await page.goto("/chat");

    await expect(page.getByTestId("chat-full-layout")).toBeVisible();
    await expect(page.getByTestId("chat-curator-column")).toBeHidden();

    // Open threads drawer and switch conversation.
    await page.getByTestId("chat-threads-toggle").click();
    const threadsCol = page.getByTestId("chat-threads-column");
    await expect(threadsCol).toBeVisible();
    await threadsCol
      .locator('[data-testid="chat-thread-item"][data-thread-id="thread-weekend"] .cf-thread-select')
      .click();
    await expect(page.getByTestId("chat-transcript")).toContainText(
      "Start with Harbor Express",
    );

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`axe-core WCAG 2 A/AA clean in ${theme}`, async ({ page }) => {
      await page.setViewportSize(DESKTOP);
      await setupChatFullEnv(page, { theme });

      const attrTheme = theme === "lights_up" ? "light" : "dark";
      await page.addInitScript((chosenTheme) => {
        window.localStorage.setItem("projectionist:ui-theme", chosenTheme);
      }, attrTheme);

      await page.goto("/chat");
      await page.evaluate((chosenTheme) => {
        document.documentElement.setAttribute("data-theme", chosenTheme);
      }, attrTheme);

      await expect(page.getByTestId("chat-full-layout")).toBeVisible();
      await expect(page.getByTestId("chat-inline-pick").first()).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include("[data-testid='chat-full-layout']")
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      const violations = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(violations, JSON.stringify(violations, null, 2)).toEqual([]);
    });
  }
});

for (const [name, viewport] of [["desktop", DESKTOP], ["phone", PHONE]] as const) {
  test(`${name}: long numbered lists keep every digit of their numbers`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const lines = (from: number, to: number) =>
      Array.from({ length: to - from + 1 }, (_, i) => `${from + i}. Example ${from + i}`).join("\n");
    await setupChatFullEnv(page, { weekendReply: `${lines(1, 100)}\n\n---\n\n${lines(101, 112)}` });
    await page.goto("/chat?thread=thread-weekend");
    const lists = page.locator(".cf-msg-md ol");
    await expect(lists).toHaveCount(2);
    // Room beside the list, against the width of its widest number.
    const spare = await lists.evaluateAll((els) =>
      els.map((el, i) => {
        const style = getComputedStyle(el);
        const ctx = document.createElement("canvas").getContext("2d")!;
        ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
        return parseFloat(style.paddingLeft) - ctx.measureText(i === 0 ? "100. " : "112. ").width;
      }),
    );
    for (const room of spare) expect(room).toBeGreaterThanOrEqual(0);
  });
}

test("the Saved link shows a drawn icon, not a letter", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await setupChatFullEnv(page);
  await page.goto("/chat");
  const saved = page.getByTestId("chat-saved-link");
  await expect(saved.locator("svg")).toBeVisible();
  await expect(saved).toHaveText("Saved");
  // One line each: the button and the link share the row.
  const button = await page.getByTestId("chat-new-thread").evaluate((el) => el.scrollHeight <= el.clientHeight);
  expect(button).toBe(true);
});
