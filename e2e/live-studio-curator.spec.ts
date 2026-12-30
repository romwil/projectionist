import { test, expect, type Page, type Route } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

/** Live Studio phase 3 · the Curator drafts a channel from a sentence (mocked app, placeholder names). */

const HOUR = 3600_000;

function draft(id = "d-1") {
  const now = Date.now();
  return {
    id,
    sentence: "Show A in the morning, noir at night",
    channel: {
      name: "Example Draft",
      enabled: false,
      youth_safe: false,
      rules: { intent: "Show A in the morning, noir at night" },
      look: { summary: "Mornings of Show A, noir after dark." },
      sources: [
        {
          kind: "show",
          ref: "show-a",
          label: "Show A",
          weight: "high",
          order: "in_order",
        },
        {
          kind: "filter",
          ref: "",
          label: "Film-Noir",
          filters: { genres: ["Film-Noir"] },
          order: "shuffle",
        },
      ],
      blocks: [
        {
          label: "Mornings",
          days: "1111111",
          start_min: 360,
          end_min: 720,
          pattern: "mix",
          source_ids: ["#0"],
          feature_source_id: "",
        },
      ],
    },
    summary: "Mornings of Show A, noir after dark.",
    warnings: ["Skipped “Invented Show”: it isn't in your library."],
    source: "curator",
    airings: [
      {
        id: "a1",
        starts_at_ms: now,
        ends_at_ms: now + HOUR,
        kind: "content",
        title: "Pilot",
        show_title: "Show A",
      },
      {
        id: "a2",
        starts_at_ms: now + HOUR,
        ends_at_ms: now + 2 * HOUR,
        kind: "content",
        title: "Movie A",
        show_title: null,
      },
    ],
  };
}

type Calls = { drafts: string[]; created: Record<string, unknown>[] };

async function mockDraft(page: Page): Promise<Calls> {
  const calls: Calls = { drafts: [], created: [] };
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const resp = await route.fetch();
    const body = await resp.json();
    body.features = {
      ...(body.features || {}),
      live_channels_enabled: true,
      live_studio: true,
    };
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  await page.route("**/api/admin/live-studio/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace(
      "/api/admin/live-studio",
      "",
    );
    const method = req.method();
    if (path === "/channels" && method === "GET")
      return json(route, {
        channels: [],
        count: 0,
        board: {
          on_air: 0,
          total: 0,
          built_to_ms: null,
          next_rebuild_at: "04:00",
          needs_a_look: [],
        },
      });
    if (path === "/draft" && method === "POST") {
      const sentence = (req.postDataJSON() as { sentence: string }).sentence;
      calls.drafts.push(sentence);
      if (sentence.includes("nonsense"))
        return json(
          route,
          {
            detail:
              "The curator's answer wasn't a channel. Try saying it another way.",
          },
          422,
        );
      return json(route, draft());
    }
    if (path === "/draft/chat-1") return json(route, draft("chat-1"));
    if (path === "/channels" && method === "POST") {
      calls.created.push(req.postDataJSON());
      return json(route, {
        id: "new-1",
        number: 120,
        job: { state: "running" },
      });
    }
    return json(route, {});
  });
  return calls;
}

test.describe("Live Studio · Ask the curator for a channel", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("a sentence becomes a draft with its pool, schedule and first day; nothing saved until asked", async ({
    page,
  }) => {
    const calls = await mockDraft(page);
    await page.goto("/admin/live-channels");
    await page.getByTestId("lsb-ask-curator").click();
    const dialog = page.getByTestId("lsd-draft");
    await expect(dialog).toBeVisible();
    await expect(page.getByTestId("lsd-create-on")).toBeDisabled();

    await page.getByTestId("lsd-sentence").fill("nonsense words");
    await page.getByTestId("lsd-run").click();
    await expect(page.getByTestId("lsd-error")).toContainText(
      "wasn't a channel",
    );

    await page
      .getByTestId("lsd-sentence")
      .fill("Show A in the morning, noir at night");
    await page.getByTestId("lsd-sentence").press("Enter");
    await expect(page.getByTestId("lsd-result")).toContainText("Example Draft");
    await expect(page.getByTestId("lsd-result")).toContainText("Not saved yet");
    await expect(page.getByTestId("lsd-warnings")).toContainText(
      "Invented Show",
    );
    await expect(page.getByTestId("lsd-sources")).toContainText("Show: Show A");
    await expect(page.getByTestId("lsd-blocks")).toContainText("Mornings");
    await expect(page.getByTestId("lsd-airings")).toContainText("Show A");
    expect(calls.created).toEqual([]);

    await page.getByTestId("lsd-create-off").click();
    await expect.poll(() => calls.created.length).toBe(1);
    const sent = calls.created[0] as {
      enabled: boolean;
      blocks: { source_ids: string[] }[];
      rules: { intent: string };
    };
    expect(sent.enabled).toBe(false);
    expect(sent.blocks[0].source_ids).toEqual(["#0"]);
    expect(sent.rules.intent).toBe("Show A in the morning, noir at night");
    await expect(page).toHaveURL(/\/admin\/live\/channels\/studio\/new-1\/pool/);
  });

  test("a draft the curator made in chat opens from its link", async ({
    page,
  }) => {
    const calls = await mockDraft(page);
    await page.goto("/admin/live-channels?draft=chat-1");
    await expect(page.getByTestId("lsd-result")).toContainText("Example Draft");
    await expect(page.getByTestId("lsd-sentence")).toHaveValue(
      "Show A in the morning, noir at night",
    );
    expect(calls.drafts).toEqual([]);
    await page.getByTestId("lsd-create-on").click();
    await expect
      .poll(
        () => (calls.created[0] as { enabled?: boolean } | undefined)?.enabled,
      )
      .toBe(true);
  });
});
