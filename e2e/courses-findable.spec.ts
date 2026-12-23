import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// Courses are easy to find (build queue 17, PR D): the Courses filter on
// Lists, progress and Continue on course cards, and Explore's course card.

const MEMBER = { id: "member-1", display_name: "Sam", role: "member" };

function course(overrides: Record<string, unknown> = {}) {
  return {
    id: "course-1",
    user_id: "member-1",
    name: "Example Course",
    description: "",
    list_kind: "course",
    visibility: "private",
    source: "mine",
    can_edit: true,
    is_owner: true,
    shared_with: [],
    item_count: 5,
    watched_count: 2,
    in_progress_count: 0,
    updated_at: 100,
    next_item: {
      id: "c",
      title: "Title C",
      rating_key: "rk-c",
      in_library: true,
      group_title: "Module 2",
    },
    ...overrides,
  };
}

const PLAIN = {
  id: "list-1",
  user_id: "member-1",
  name: "Plain List",
  description: "",
  list_kind: "list",
  visibility: "private",
  source: "mine",
  can_edit: true,
  is_owner: true,
  shared_with: [],
  item_count: 3,
  updated_at: 50,
};

async function setup(page: Page, lists: unknown[]) {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, { multi_user_enabled: true, live_channels_enabled: true, live_channels_ready: true });
  await mockLiveChannelsHousehold(page);
  await mockAuthUser(page, MEMBER as never);
  await page.route("**/api/lists**", async (route: Route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/lists" && route.request().method() === "GET") {
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: lists, count: lists.length }) });
      return;
    }
    await route.fallback();
  });
}

test.describe("Courses are findable", () => {
  test("the Courses filter shows only courses, with progress and Continue", async ({ page }) => {
    await setup(page, [course(), PLAIN]);
    await page.goto("/library?tab=shelves");
    await expect(page.getByTestId("list-card-list-1")).toBeVisible();

    await page.getByTestId("lists-filter-courses").click();
    await expect(page.getByTestId("list-card-list-1")).toHaveCount(0);
    const card = page.getByTestId("list-card-course-1");
    await expect(card).toBeVisible();
    await expect(card.getByTestId("list-card-course-progress")).toHaveText("2 of 5 watched");
    await expect(page.getByTestId("list-card-course-continue")).toHaveAttribute("href", /\/watch\/rk-c/);
    await expect(page.getByTestId("list-card-course-continue")).toHaveText(/Continue/);
  });

  test("Explore offers the course in progress", async ({ page }) => {
    await setup(page, [course(), PLAIN]);
    await page.goto("/explore");
    const card = page.getByTestId("explore-course-card");
    await expect(card).toBeVisible({ timeout: 15000 });
    await expect(card).toContainText("Title C");
    await expect(card).toContainText("Module 2");
    await expect(card.getByTestId("explore-course-play")).toHaveAttribute("href", /\/watch\/rk-c/);
    await expect(card.getByTestId("explore-course-open")).toHaveAttribute("href", /\/library\/shelves\/course-1/);
  });

  test("Explore shows no course card when no course is started", async ({ page }) => {
    await setup(page, [course({ watched_count: 0, in_progress_count: 0 }), PLAIN]);
    await page.goto("/explore");
    await expect(page.locator("main")).toBeVisible({ timeout: 15000 });
    await page.waitForResponse((res) => new URL(res.url()).pathname === "/api/lists").catch(() => null);
    await expect(page.getByTestId("explore-course-card")).toHaveCount(0);
  });
});
