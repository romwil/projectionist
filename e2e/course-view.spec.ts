import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// Course view on the list detail page (build queue 17, PR C): modules with
// progress and Mark studied, notes in Markdown, Play/Resume, Continue, Discuss.

const MEMBER = { id: "member-1", display_name: "Sam", role: "member" };

function item(id: string, position: number, extra: Record<string, unknown> = {}) {
  return {
    id,
    list_id: "course-1",
    media_type: "movie",
    tmdb_id: 9000 + position,
    title: `Title ${id.toUpperCase()}`,
    position,
    note: "",
    year: 1990 + position,
    runtime_min: 100,
    duration_ms: 100 * 60_000,
    poster_url: "",
    rating_key: `rk-${id}`,
    in_library: true,
    watch_state: "unwatched",
    view_offset_ms: 0,
    ...extra,
  };
}

function course(overrides: Record<string, unknown> = {}) {
  return {
    id: "course-1",
    user_id: "member-1",
    name: "Example Course",
    description: "A placeholder course.",
    list_kind: "course",
    visibility: "private",
    source: "mine",
    can_edit: true,
    is_owner: true,
    shared_with: [],
    item_count: 3,
    watched_count: 1,
    next_item_id: "b",
    items: [
      item("a", 0, {
        group_title: "Origins",
        group_subtitle: "Where it starts",
        note: "Watch the **framing** in the opening.",
        watch_state: "watched",
      }),
      item("b", 1, { group_title: "Origins", watch_state: "in_progress", view_offset_ms: 600_000 }),
      item("c", 2, { group_title: "Later years" }),
    ],
    ...overrides,
  };
}

async function setup(page: Page, payload = course()) {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, { multi_user_enabled: true, live_channels_enabled: true, live_channels_ready: true });
  await mockLiveChannelsHousehold(page);
  await mockAuthUser(page, MEMBER as never);
  const studied: unknown[] = [];
  const sessions = [
    { id: "s1", item_ids: ["a", "b"], completed_at: null },
    { id: "s2", item_ids: ["c"], completed_at: null },
  ];
  await page.route("**/api/lists/course-1", (route: Route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payload) }),
  );
  await page.route("**/api/syllabus/courses/course-1", (route: Route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ list_id: "course-1", sessions: route.request().method() === "POST" ? sessions : [] }),
    }),
  );
  await page.route("**/api/syllabus/sessions/*", async (route: Route) => {
    studied.push({ url: route.request().url(), body: route.request().postDataJSON() });
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
  });
  return { studied };
}

test.describe("Course view", () => {
  test("a title you don't own shows its letter when it has no picture", async ({ page }) => {
    const art = "/api/library/art/movie/9000?id_type=outside&kind=poster";
    await page.route("**/api/library/art/**", (route: Route) => route.fulfill({ status: 404, body: "" }));
    await setup(
      page,
      course({ list_kind: "list", items: [item("a", 0, { in_library: false, rating_key: "", poster_url: art })] }),
    );
    await page.goto("/library/shelves/course-1");
    await expect(page.locator(".ld-thumb")).toHaveText("T");
    await expect(page.locator(".ld-thumb img")).toHaveCount(0);
  });

  test("modules, notes, progress, Continue, Play and Mark studied", async ({ page }) => {
    const { studied } = await setup(page);
    await page.goto("/library/shelves/course-1");

    const modules = page.getByTestId("course-module");
    await expect(modules).toHaveCount(2);
    await expect(modules.nth(0)).toContainText("Origins");
    await expect(modules.nth(0)).toContainText("Where it starts");
    await expect(modules.nth(0).getByTestId("course-module-count")).toHaveText("1 of 2 watched");
    await expect(modules.nth(1)).toContainText("Later years");

    // The note renders as Markdown, in full.
    await expect(page.getByTestId("course-item-note").locator("strong")).toHaveText("framing");
    await expect(page.getByTestId("course-item-watched")).toHaveCount(1);
    await expect(page.getByTestId("course-item-in-progress")).toHaveCount(1);
    await expect(page.getByTestId("course-progress")).toContainText("1 of 3 watched");

    // Row Play buttons: Resume for the one in progress.
    const plays = page.getByTestId("course-item-play");
    await expect(plays.nth(1)).toHaveText(/Resume/);

    // Mark studied builds the sessions, then posts to the module's session.
    await modules.nth(1).getByTestId("course-mark-studied").click();
    await expect(modules.nth(1).getByTestId("course-mark-studied")).toHaveText(/Studied/);
    expect(studied).toHaveLength(1);
    expect((studied[0] as { url: string }).url).toContain("/api/syllabus/sessions/s2");
    expect((studied[0] as { body: unknown }).body).toEqual({ completed: true });

    // Continue goes to the next title.
    await expect(page.getByTestId("course-continue")).toContainText("Continue course");
    await expect(page.getByTestId("course-continue")).toContainText("Title B");
    await page.getByTestId("course-continue").click();
    await expect(page).toHaveURL(/\/watch\/rk-b/);
  });

  test("Discuss opens chat with the course, the title and its note", async ({ page }) => {
    await setup(page);
    await page.goto("/library/shelves/course-1");
    await page.getByTestId("course-item-discuss").first().click();
    await expect(page).toHaveURL(/\/chat/);
    const composer = page.getByTestId("composer-input");
    await expect(composer).toHaveValue(/"Example Course"/);
    await expect(composer).toHaveValue(/Title A \(1990\)/);
    await expect(composer).toHaveValue(/module "Origins"/);
    await expect(composer).toHaveValue(/\*\*framing\*\*/);
  });

  test("a course with no modules or notes offers to have the Curator organize it", async ({ page }) => {
    await setup(
      page,
      course({
        items: [item("a", 0), item("b", 1)],
        watched_count: 0,
        next_item_id: "a",
      }),
    );
    await page.goto("/library/shelves/course-1");
    await expect(page.getByTestId("course-module")).toHaveCount(1);
    await expect(page.getByTestId("course-mark-studied")).toHaveCount(0);
    await expect(page.getByTestId("course-continue")).toContainText("Start course");
    await page.getByTestId("course-organize-link").click();
    await expect(page).toHaveURL(/\/chat/);
    await expect(page.getByTestId("composer-input")).toHaveValue(/organize my course "Example Course"/);
  });
});
