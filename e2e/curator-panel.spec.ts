import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// Ask the curator side panel (design/specs/system.md §7, boards/system/curator-panel):
// 440 px right-side overlay on desktop, bottom sheet on phone (< 700 px),
// grounded context chip + POST context payload, shared thread with /chat,
// available to everyone (not gated behind "New look"), clean axe-core in both themes.

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

const OWNER = { id: "owner-1", display_name: "Alex", role: "owner" };

function sseBody(events: Array<{ event: string; data: Record<string, unknown> }>) {
  return (
    events
      .map((entry) => `event: ${entry.event}\ndata: ${JSON.stringify(entry.data)}\n\n`)
      .join("") + "\n"
  );
}

async function setupSignedIn(
  page: Page,
  { theme = "dark" }: { theme?: string } = {},
) {
  await mockFeatures(page, {
    multi_user_enabled: true,
    live_channels_enabled: false,
    live_channels_ready: false,
  });
  await mockAuthUser(page, {
    ...OWNER,
    ui_theme: theme,
  } as never);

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
        default_persona_id: "default",
        personas: [
          {
            id: "default",
            name: "Ada",
            tagline: "Warm midnight programmer",
            is_default: true,
          },
        ],
      }),
    }),
  );
}

async function mockSampleTitleDetail(page: Page) {
  await page.route("**/api/title/movie/42/relations**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ cast: [], crew: [], similar: [], collections: [] }),
    }),
  );
  await page.route("**/api/title/movie/42**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        media_type: "movie",
        tmdb_id: 42,
        rating_key: "rk-101",
        title: "Sample Noir Feature",
        year: 1949,
        runtime_minutes: 104,
        content_rating: "PG",
        in_library: true,
        genres: ["Noir", "Mystery"],
        overview: "A shadowed city mystery set on a rainy evening.",
      }),
    }),
  );
}

test.describe("Ask the curator side panel", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
  });

  test("desktop: opens from topbar, closes with button and Escape", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    await setupSignedIn(page);
    await page.goto("/explore");

    // Open from topbar Ask the curator pill.
    await page.getByTestId("topbar-ask-link").click();
    const dialog = page.getByTestId("curator-panel");
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute("role", "dialog");
    await expect(dialog).toHaveAttribute("aria-modal", "true");
    await expect(dialog).toContainText("Ada");

    // 440 px right-anchored overlay on desktop.
    const box = await dialog.boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.width)).toBe(440);
    expect(Math.round(box!.x + box!.width)).toBe(DESKTOP.width);

    // Esc closes and restores focus to trigger.
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(page.getByTestId("topbar-ask-link")).toBeFocused();

    // Re-open and close via close button.
    await page.getByTestId("topbar-ask-link").click();
    await expect(dialog).toBeVisible();
    await page.getByTestId("curator-panel-close").click();
    await expect(dialog).toBeHidden();
  });

  for (const outcome of ["arrives late", "fails"] as const) {
    test(`works while the reply formatter ${outcome}`, async ({ page }) => {
      let pageLoads = 0;
      page.on("load", () => (pageLoads += 1));
      let deliver = () => {};
      const delivered = new Promise<void>((resolve) => (deliver = resolve));
      await page.route("**/assets/MessageText-*.js", async (route) => {
        if (outcome === "fails") return route.abort();
        await delivered;
        return route.continue();
      });
      await page.setViewportSize(DESKTOP);
      await setupSignedIn(page);
      await page.route("**/api/chat/stream", (route) =>
        route.fulfill({
          status: 200,
          contentType: "text/event-stream",
          body: sseBody([
            {
              event: "done",
              data: {
                session_id: "shared-thread",
                message_id: "asst-1",
                blocks: [{ type: "text", content: "Try **Lighter Comedy** tonight." }],
              },
            },
          ]),
        }),
      );
      await page.goto("/explore");

      // The dialog and its keys are there at once.
      const dialog = page.getByTestId("curator-panel");
      await page.getByTestId("topbar-ask-link").click();
      await expect(dialog.getByRole("textbox")).toBeFocused();
      await page.keyboard.press("Escape");
      await expect(dialog).toBeHidden();

      // A reply can be read before it is formatted.
      await page.getByTestId("topbar-ask-link").click();
      await dialog.getByRole("textbox").fill("Something light?");
      await page.keyboard.press("Enter");
      const reply = dialog.getByTestId("curator-panel-msg-assistant").last();
      await expect(reply).toContainText("Lighter Comedy");
      await expect(reply.locator("strong")).toHaveCount(0);

      if (outcome === "arrives late") {
        deliver();
        await expect(reply.locator("strong")).toHaveText("Lighter Comedy");
      }
      await expect(dialog).toBeVisible();
      // A missing formatter is no reason to reload the page under someone.
      expect(pageLoads).toBe(1);
    });
  }

  for (const opened of ["a saved conversation", "a conversation the server has not seen"] as const) {
    test(`keeps a question sent while ${opened} is loading`, async ({ page }) => {
      const saved = opened === "a saved conversation";
      const openId = saved ? "saved-thread" : "unseen-thread";
      let deliver = () => {};
      const delivered = new Promise<void>((resolve) => (deliver = resolve));
      const messageReads: string[] = [];
      await page.addInitScript((id) => {
        if (!localStorage.getItem("curatorx_session")) {
          localStorage.setItem("curatorx_session", id);
        }
      }, openId);
      await page.setViewportSize(DESKTOP);
      await setupSignedIn(page);
      await page.route("**/api/chat/threads", (route) =>
        route.fulfill({
          json: { threads: [{ id: "saved-thread", title: "Earlier", persona_id: "default" }] },
        }),
      );
      await page.route("**/api/chat/threads/*/messages", async (route) => {
        const id = new URL(route.request().url()).pathname.split("/").at(-2)!;
        messageReads.push(id);
        await delivered;
        if (id !== "saved-thread") {
          return route.fulfill({ status: 404, json: { detail: "Thread not found" } });
        }
        return route.fulfill({
          json: {
            session_id: id,
            messages: [
              { id: "old-1", role: "user", blocks: [{ type: "text", content: "Old question" }] },
            ],
          },
        });
      });
      const postedTo: unknown[] = [];
      await page.route("**/api/chat/stream", (route) => {
        const body = route.request().postDataJSON();
        postedTo.push(body.session_id);
        return route.fulfill({
          status: 200,
          contentType: "text/event-stream",
          body: sseBody([
            {
              event: "done",
              data: {
                session_id: body.session_id,
                message_id: `asst-${postedTo.length}`,
                blocks: [{ type: "text", content: `Reply ${postedTo.length}` }],
              },
            },
          ]),
        });
      });
      await page.goto("/explore");
      await page.getByTestId("topbar-ask-link").click();
      const dialog = page.getByTestId("curator-panel");
      await expect.poll(() => messageReads).toContain(openId);

      const questions = dialog.getByTestId("curator-panel-msg-user");
      const replies = dialog.getByTestId("curator-panel-msg-assistant");
      await dialog.getByRole("textbox").fill("First question");
      await page.keyboard.press("Enter");
      await expect(replies).toContainText(["Reply 1"]);

      // The held load finishes only now.
      deliver();
      await expect(dialog.getByText("Loading conversation…")).toBeHidden();
      await expect(questions).toContainText(["First question"]);
      await expect(replies).toContainText(["Reply 1"]);

      // The next question goes to the same conversation, here and in full chat.
      await dialog.getByRole("textbox").fill("Second question");
      await page.keyboard.press("Enter");
      await expect(replies).toContainText(["Reply 1", "Reply 2"]);
      await expect(questions).toContainText(["First question", "Second question"]);
      expect(postedTo).toEqual([openId, openId]);
      expect(await page.evaluate(() => localStorage.getItem("curatorx_session"))).toBe(openId);
    });
  }

  test("title context chip, POST context payload, response + inline card, and full-chat handoff", async ({
    page,
  }) => {
    await page.setViewportSize(DESKTOP);
    await setupSignedIn(page);
    await mockSampleTitleDetail(page);

    const postedBodies: Array<Record<string, unknown>> = [];
    const watchlistPosts: Array<Record<string, unknown>> = [];

    await page.route("**/api/chat/stream", async (route) => {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      postedBodies.push(body);
      const replyBlocks = [
        {
          type: "text",
          content: "Try a lighter caper from your shelf if you want the same pace.",
        },
        { type: "sources", items: [{ title: "Example Film", url: "https://en.wikipedia.org/wiki/Example_Film", license: "CC BY-SA 4.0" }] },
        {
          type: "title_cards",
          items: [
            {
              title: "Lighter Comedy",
              year: 1951,
              media_type: "movie",
              genres: ["Comedy"],
              runtime_minutes: 92,
              in_library: true,
              rating_key: "rk-202",
              tmdb_id: 202,
            },
          ],
        },
      ];
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: sseBody([
          { event: "token", data: { content: "Try a lighter caper " } },
          {
            event: "done",
            data: {
              session_id: body.session_id || "shared-thread",
              message_id: "asst-1",
              blocks: replyBlocks,
            },
          },
        ]),
      });
    });

    await page.route("**/api/watchlist", async (route) => {
      if (route.request().method() === "POST") {
        watchlistPosts.push(route.request().postDataJSON() as Record<string, unknown>);
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ id: "pin-9", ok: true }),
        });
        return;
      }
      await route.fallback();
    });

    await page.goto("/title/movie/42");
    await expect(page.getByTestId("title-detail-page")).toBeVisible();

    await page.getByTestId("topbar-ask-link").click();
    const dialog = page.getByTestId("curator-panel");
    await expect(dialog).toBeVisible();

    // Context chip shows the active title.
    await expect(page.getByTestId("curator-panel-context")).toContainText(
      "About Sample Noir Feature (1949)",
    );

    // Send a message and verify POST /api/chat/stream receives grounded context.
    await page.getByTestId("curator-panel-input").fill("Something lighter instead?");
    await page.getByTestId("curator-panel-send").click();

    await expect(page.getByTestId("curator-panel-msg-user").last()).toContainText(
      "Something lighter instead?",
    );
    await expect(page.getByTestId("curator-panel-msg-assistant").last()).toContainText(
      "Try a lighter caper from your shelf",
    );

    expect(postedBodies.length).toBe(1);
    expect(postedBodies[0].context).toEqual({
      type: "title",
      id: "rk-101",
      title: "Sample Noir Feature (1949)",
    });

    // Inline recommendation card with Play + Add to watchlist.
    const card = page.getByTestId("curator-panel-title-card");
    await expect(card).toContainText("Lighter Comedy (1951)");
    const sources = page.getByTestId("answer-sources");
    await expect(sources).toHaveText("Read on Wikipedia: Example Film (CC BY-SA 4.0)");
    await expect(sources.getByRole("link")).toHaveAttribute("href", "https://en.wikipedia.org/wiki/Example_Film");
    await expect(card).toContainText("Comedy · 1h 32m · in your library");
    await card.getByRole("button", { name: "Add to watchlist" }).click();
    await expect(card.getByRole("button", { name: "On watchlist" })).toBeVisible();
    expect(watchlistPosts.length).toBe(1);

    // Play names the pick it came from.
    const starts: Array<Record<string, unknown>> = [];
    await page.route("**/api/library/playback/start", async (route) => {
      starts.push(route.request().postDataJSON());
      await route.fulfill({ status: 409, json: { detail: "Not in this test." } });
    });
    await card.getByRole("button", { name: /^Play/ }).click();
    await expect.poll(() => starts[0]?.rec).toBe("chat:asst-1");
    await page.goBack();
    await page.getByTestId("topbar-ask-link").click();

    // Open full chat link closes panel and lands on /chat.
    await page.getByTestId("curator-panel-open-full").click();
    await expect(page).toHaveURL(/\/chat/);
    await expect(page.getByTestId("curator-panel")).toBeHidden();
  });

  test("phone: renders as a bottom sheet with zero horizontal overflow", async ({ page }) => {
    await page.setViewportSize(PHONE);
    await setupSignedIn(page);
    await page.goto("/explore");

    await page.getByTestId("bottom-nav-chat").click();
    const dialog = page.getByTestId("curator-panel");
    await expect(dialog).toBeVisible();

    const box = await dialog.boundingBox();
    expect(box).not.toBeNull();
    expect(Math.round(box!.width)).toBe(PHONE.width);
    expect(box!.y).toBeGreaterThan(60);
    expect(Math.round(box!.y + box!.height)).toBe(PHONE.height);

    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - window.innerWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });

  for (const theme of ["dark", "light"] as const) {
    test(`axe-core clean in ${theme === "dark" ? "Lights Down" : "Lights Up"}`, async ({
      page,
    }) => {
      await page.setViewportSize(DESKTOP);
      await setupSignedIn(page, { theme });
      await mockSampleTitleDetail(page);

      await page.addInitScript((chosenTheme) => {
        window.localStorage.setItem("projectionist:ui-theme", chosenTheme);
      }, theme);

      await page.goto("/title/movie/42");
      await page.evaluate((chosenTheme) => {
        document.documentElement.setAttribute("data-theme", chosenTheme);
      }, theme);

      await page.getByTestId("topbar-ask-link").click();
      await expect(page.getByTestId("curator-panel")).toBeVisible();
      await expect(page.getByTestId("curator-panel-context")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .include("[data-testid='curator-panel']")
        .analyze();
      const serious = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(serious, JSON.stringify(serious, null, 2)).toEqual([]);
    });
  }
});
