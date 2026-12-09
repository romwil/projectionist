import { expect, test } from "@playwright/test";
import { mockChatFailure, mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Chat workspace", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await page.goto("/chat");
    await page.getByTestId("composer-input").waitFor();
  });

  test("loads full chat workspace with composer, transcript, and threads rail", async ({ page }) => {
    await expect(page.getByTestId("chat-full-layout")).toBeVisible();
    await expect(page.getByTestId("chat-transcript")).toBeVisible();
    await expect(page.getByTestId("composer-input")).toBeVisible();
    await expect(page.getByTestId("chat-send-btn")).toBeVisible();
    await expect(page.getByTestId("chat-threads-column")).toBeVisible();
  });

  test("shows empty state on new thread", async ({ page }) => {
    await expect(page.getByTestId("chat-empty-state")).toBeVisible();
    await expect(page.getByTestId("chat-message-user")).toHaveCount(0);
  });

  test("submit chat records user and assistant messages", async ({ page }) => {
    await page.getByTestId("composer-input").fill("Find neo-noir films");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-error")).toHaveCount(0);

    await expect(page.getByTestId("chat-transcript")).toBeVisible();
    await expect(page.getByTestId("chat-message-curator")).toContainText("Echo:");
    await expect(page.getByTestId("chat-message-user")).toContainText("Find neo-noir films");
  });

  test("shows typing indicator while waiting for response", async ({ page }) => {
    await page.route("**/api/chat/stream**", async (route) => {
      const method = route.request().method();
      if (method !== "POST" && method !== "GET") {
        await route.continue();
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
      let sessionId = "";
      if (method === "POST") {
        try {
          sessionId = String(route.request().postDataJSON()?.session_id || "");
        } catch {
          sessionId = "";
        }
      } else {
        sessionId = new URL(route.request().url()).searchParams.get("session_id") || "";
      }
      sessionId = sessionId || crypto.randomUUID().replace(/-/g, "");
      const payload = {
        type: "done",
        session_id: sessionId,
        message: {
          id: "assistant-slow",
          role: "assistant",
          blocks: [{ type: "text", content: "Slow reply ready." }],
          created_at: Math.floor(Date.now() / 1000),
          lens_id: "general",
        },
        pending_tokens: [],
      };
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        body: `event: done\ndata: ${JSON.stringify(payload)}\n\n`,
      });
    });

    await page.getByTestId("composer-input").fill("Slow response test");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-typing")).toBeVisible();
    await expect(page.getByTestId("chat-typing")).toContainText("Thinking");
  });

  test("shows visible error when chat API fails", async ({ page }) => {
    await mockChatFailure(page, "LLM provider unavailable");
    await page.reload();
    await page.getByTestId("composer-input").waitFor();

    await page.getByTestId("composer-input").fill("This should fail");
    await page.getByTestId("chat-send-btn").click();

    await expect(page.getByTestId("chat-error")).toBeVisible();
    await expect(page.getByTestId("chat-error")).toContainText("LLM provider unavailable");
  });

  test("creates and switches between chat threads", async ({ page }) => {
    await expect(page.getByTestId("chat-threads-column")).toBeVisible();

    const composer = page.getByTestId("composer-input");
    await composer.fill("Thread one message");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-message-user")).toContainText("Thread one message");

    await page.getByTestId("chat-new-thread").click();
    await expect(page.getByTestId("chat-message-user")).toHaveCount(0);

    await composer.fill("Thread two message");
    await page.getByTestId("chat-send-btn").click();
    await expect(page.getByTestId("chat-message-user")).toContainText("Thread two message");

    const firstThread = page.getByTestId("chat-thread-item").filter({ hasText: "Thread one message" }).first();
    await firstThread.click();
    await expect(page.getByTestId("chat-message-user")).toContainText("Thread one message");
    await expect(page.getByTestId("chat-message-user")).not.toContainText("Thread two message");
  });

  test("library query API returns honest decade slice metadata", async ({ page }) => {
    const data = await page.evaluate(async () => {
      const res = await fetch("/api/library/query?year_from=1970&year_to=1979&media_type=movie");
      return res.json();
    });
    expect(data.total_matched).toBe(142);
    expect(data.has_more).toBe(true);
    expect(data.items[0].year).toBe(1979);
  });

  test("TV progress API returns show completion metadata", async ({ page }) => {
    const data = await page.evaluate(async () => {
      const res = await fetch("/api/library/tv/progress?group_by=show&in_progress_only=true");
      return res.json();
    });
    expect(data.buckets[0].completion_percent).toBe(50);
    expect(data.buckets[0].show_title).toBe("The Wire");
  });
});
