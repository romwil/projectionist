import { expect, test, type Page } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

// A Play that began with the curator tells the server which answer it came from,
// however the title was opened. The same title opened elsewhere says nothing.

const REC = "chat:asst-1";
const CARD = { media_type: "movie", tmdb_id: 42, title: "Sample Noir Feature", year: 1949, in_library: true };

async function setup(page: Page, card: Record<string, unknown> = CARD) {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, { multi_user_enabled: true, live_channels_enabled: false, live_channels_ready: false });
  await mockAuthUser(page, { id: "owner-1", display_name: "Alex", role: "owner" } as never);
  await page.route("**/api/title/movie/42**", (route) =>
    route.fulfill({
      json: route.request().url().includes("/relations")
        ? { cast: [], crew: [], similar: [], collections: [] }
        : { ...CARD, rating_key: "rk-101", runtime_minutes: 104, genres: ["Noir"], overview: "Rain." },
    }),
  );
  await page.route("**/api/chat/stream", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: `event: done\ndata: ${JSON.stringify({
        session_id: "thread-1",
        message_id: "asst-1",
        blocks: [
          { type: "text", content: "Try [Sample Noir Feature](/title/movie/42)." },
          { type: "title_cards", items: [card] },
        ],
      })}\n\n`,
    }),
  );
  const opened: unknown[] = [];
  await page.route("**/api/curator/picks/opened", (route) => {
    opened.push(route.request().postDataJSON());
    return route.fulfill({ json: { ok: true } });
  });
  return opened;
}

async function recSentByPlay(page: Page): Promise<string> {
  const started = page.waitForRequest(
    (r) => r.method() === "POST" && /playback/.test(r.url()) && Boolean(r.postData()?.includes('"rating_key":"rk-101"')) && !/events|prepare/.test(r.url()),
  );
  await page.locator('a[href*="/watch/rk-101"]').first().click();
  return String((await started).postDataJSON().rec || "");
}

async function askInPanel(page: Page) {
  await page.goto("/explore");
  await page.getByTestId("topbar-ask-link").click();
  const panel = page.getByTestId("curator-panel");
  await panel.getByRole("textbox").fill("Something with rain?");
  await page.keyboard.press("Enter");
  return panel;
}

test("a card's title window passes the pick on, and says it was opened", async ({ page }) => {
  const opened = await setup(page);
  const panel = await askInPanel(page);
  await panel.getByTestId("curator-panel-card-link").click();
  await expect.poll(() => opened).toEqual([{ rec: REC, rating_key: "rk-101" }]);
  expect(await recSentByPlay(page)).toBe(REC);
});

test("Play on the card itself starts the film and passes the pick on", async ({ page }) => {
  await setup(page, { ...CARD, rating_key: "rk-101" });
  const panel = await askInPanel(page);
  const started = page.waitForRequest(
    (r) => r.method() === "POST" && /playback/.test(r.url()) && Boolean(r.postData()?.includes('"rating_key":"rk-101"')) && !/events|prepare/.test(r.url()),
  );
  await panel.getByTestId("curator-panel-title-card").getByRole("button", { name: "Play" }).click();
  await expect(page).toHaveURL(/\/watch\/rk-101/);
  expect((await started).postDataJSON().rec).toBe(REC);
});

test("so does the full title page, from a title named in the text", async ({ page }) => {
  await setup(page);
  const panel = await askInPanel(page);
  const href = await panel.getByTestId("message-title-link").first().getAttribute("href");
  await page.goto(String(href));
  expect(await recSentByPlay(page)).toBe(REC);
});

test("the full chat page passes the pick on too", async ({ page }) => {
  await setup(page);
  await page.goto("/chat");
  await page.getByRole("textbox").first().fill("Something with rain?");
  await page.keyboard.press("Enter");
  await page.getByTestId("chat-inline-pick").first().click();
  expect(await recSentByPlay(page)).toBe(REC);
});

test("the same title opened another way claims nothing", async ({ page }) => {
  const opened = await setup(page);
  await page.goto("/title/movie/42");
  expect(await recSentByPlay(page)).toBe("");
  expect(opened).toEqual([]);
});
