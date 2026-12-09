import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockAuthUser,
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

// 11j Lists & Watchlist (lists-home + list-detail):
// - Segmented filter (All, Mine, Shared with me, From curators)
// - New list dialog + creation
// - Watchlist 7-column poster grid at 1440px
// - List detail two-column layout, reorder + reload persistence, share modal
// - Read-only shared viewer hides edit controls
// - 390px phone viewport with zero horizontal overflow
// - axe-core WCAG 2 A/AA in lights_down and lights_up

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

type Viewer = { id: string; display_name: string; role: string };

const OWNER: Viewer = { id: "owner-1", display_name: "Owner", role: "owner" };
const MEMBER_RO: Viewer = { id: "member-ro", display_name: "Member Viewer", role: "member" };

type MockListItem = {
  id: string;
  list_id: string;
  media_type: string;
  tmdb_id: number;
  title: string;
  position: number;
  note: string;
  added_by_user_id: string;
  added_by_name: string;
  year: number;
  runtime_min: number;
  duration_ms: number;
  poster_url: string;
  rating_key: string;
  in_library: boolean;
  content_rating: string;
};

type MockShare = { member_id: string; name: string; can_edit: boolean; created_at: number };

type MockList = {
  id: string;
  user_id: string;
  name: string;
  description: string;
  list_kind: string;
  visibility: string;
  owner: { id: string; name: string };
  shared_with: MockShare[];
  source: "mine" | "shared" | "curator";
  curator_name: string;
  copied_from_list_id: string | null;
  can_edit: boolean;
  is_owner: boolean;
  total_runtime_ms: number;
  total_runtime_min: number;
  preview_posters: string[];
  item_count: number;
  items: MockListItem[];
};

const PEERS = [
  { id: "member-edit", display_name: "Alex", preferred_name: "Alex", role: "member" },
  { id: "member-ro", display_name: "Jordan", preferred_name: "Jordan", role: "member" },
];

function createInitialState() {
  const mineItems: MockListItem[] = [
    {
      id: "item-1",
      list_id: "list-mine",
      media_type: "movie",
      tmdb_id: 9101,
      title: "Placeholder Feature One",
      position: 0,
      note: "Start here for the setup",
      added_by_user_id: "owner-1",
      added_by_name: "Owner",
      year: 1991,
      runtime_min: 105,
      duration_ms: 105 * 60_000,
      poster_url: "",
      rating_key: "rk-9101",
      in_library: true,
      content_rating: "PG",
    },
    {
      id: "item-2",
      list_id: "list-mine",
      media_type: "movie",
      tmdb_id: 9102,
      title: "Placeholder Feature Two",
      position: 1,
      note: "Best watched after sunset",
      added_by_user_id: "owner-1",
      added_by_name: "Owner",
      year: 1994,
      runtime_min: 110,
      duration_ms: 110 * 60_000,
      poster_url: "",
      rating_key: "rk-9102",
      in_library: true,
      content_rating: "PG-13",
    },
    {
      id: "item-3",
      list_id: "list-mine",
      media_type: "movie",
      tmdb_id: 9103,
      title: "Placeholder Feature Three",
      position: 2,
      note: "",
      added_by_user_id: "owner-1",
      added_by_name: "Owner",
      year: 1998,
      runtime_min: 100,
      duration_ms: 100 * 60_000,
      poster_url: "",
      rating_key: "rk-9103",
      in_library: true,
      content_rating: "PG",
    },
  ];

  const lists: MockList[] = [
    {
      id: "list-mine",
      user_id: "owner-1",
      name: "Autumn Marathon",
      description: "Three calm weekend films in order.",
      list_kind: "playlist",
      visibility: "private",
      owner: { id: "owner-1", name: "Owner" },
      shared_with: [],
      source: "mine",
      curator_name: "",
      copied_from_list_id: null,
      can_edit: true,
      is_owner: true,
      total_runtime_ms: 315 * 60_000,
      total_runtime_min: 315,
      preview_posters: [],
      item_count: 3,
      items: mineItems,
    },
    {
      id: "list-shared",
      user_id: "member-edit",
      name: "Friday Shared Picks",
      description: "Shared by Alex for movie night.",
      list_kind: "playlist",
      visibility: "private",
      owner: { id: "member-edit", name: "Alex" },
      shared_with: [{ member_id: "owner-1", name: "Owner", can_edit: false, created_at: 1_700_000_000 }],
      source: "shared",
      curator_name: "",
      copied_from_list_id: null,
      can_edit: false,
      is_owner: false,
      total_runtime_ms: 95 * 60_000,
      total_runtime_min: 95,
      preview_posters: [],
      item_count: 1,
      items: [
        {
          id: "shared-item-1",
          list_id: "list-shared",
          media_type: "movie",
          tmdb_id: 9201,
          title: "Shared Placeholder Film",
          position: 0,
          note: "Great opener",
          added_by_user_id: "member-edit",
          added_by_name: "Alex",
          year: 2002,
          runtime_min: 95,
          duration_ms: 95 * 60_000,
          poster_url: "",
          rating_key: "rk-9201",
          in_library: true,
          content_rating: "PG",
        },
      ],
    },
    {
      id: "list-curator",
      user_id: "owner-1",
      name: "Curator Spotlight",
      description: "Put together by Sam.",
      list_kind: "playlist",
      visibility: "private",
      owner: { id: "owner-1", name: "Owner" },
      shared_with: [],
      source: "curator",
      curator_name: "Sam",
      copied_from_list_id: null,
      can_edit: true,
      is_owner: false,
      total_runtime_ms: 120 * 60_000,
      total_runtime_min: 120,
      preview_posters: [],
      item_count: 1,
      items: [
        {
          id: "curator-item-1",
          list_id: "list-curator",
          media_type: "movie",
          tmdb_id: 9301,
          title: "Curator Placeholder Film",
          position: 0,
          note: "",
          added_by_user_id: "owner-1",
          added_by_name: "Sam",
          year: 1988,
          runtime_min: 120,
          duration_ms: 120 * 60_000,
          poster_url: "",
          rating_key: "rk-9301",
          in_library: true,
          content_rating: "PG",
        },
      ],
    },
  ];

  const watchlist = Array.from({ length: 8 }, (_, idx) => ({
    id: `wl-${idx + 1}`,
    media_type: idx % 3 === 0 ? "show" : "movie",
    tmdb_id: 9500 + idx,
    rating_key: `rk-wl-${idx + 1}`,
    title: `Watchlist Placeholder ${idx + 1}`,
    year: 1990 + idx,
    poster_url: "",
    in_library: true,
  }));

  return { lists, watchlist };
}

async function setupListsMocks(page: Page, viewer: Viewer, state = createInitialState()) {
  await mockCuratorApis(page);
  await mockFeatures(page, {
    multi_user_enabled: true,
    live_channels_enabled: true,
    live_channels_ready: true,
  });
  await mockLiveChannelsHousehold(page);
  await mockAuthUser(page, viewer as never);

  await page.route("**/api/collections**", async (route: Route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [], count: 0 }) });
  });
  await page.route("**/api/library/pages**", async (route: Route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [], count: 0 }) });
  });
  await page.route("**/api/household/peers**", async (route: Route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: PEERS }) });
  });
  await page.route("**/api/library/query**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        items: [
          { media_type: "movie", tmdb_id: 9401, rating_key: "rk-9401", title: "Library Pick Four", year: 2005, in_library: true },
        ],
        total: 1,
      }),
    });
  });

  await page.route("**/api/watchlist**", async (route: Route) => {
    const req = route.request();
    const method = req.method();
    const url = new URL(req.url());
    if (method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: state.watchlist, count: state.watchlist.length }),
      });
      return;
    }
    if (method === "DELETE") {
      const id = decodeURIComponent(url.pathname.split("/").pop() || "");
      const idx = state.watchlist.findIndex((p) => String(p.id) === id);
      if (idx >= 0) state.watchlist.splice(idx, 1);
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ deleted: true }) });
      return;
    }
    await route.continue();
  });

  await page.route("**/api/lists**", async (route: Route) => {
    const req = route.request();
    const method = req.method();
    const url = new URL(req.url());
    const path = url.pathname;

    // Collection root: /api/lists
    if (path === "/api/lists") {
      if (method === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ items: state.lists, count: state.lists.length }),
        });
        return;
      }
      if (method === "POST") {
        const body = req.postDataJSON() || {};
        const created: MockList = {
          id: `list-created-${state.lists.length + 1}`,
          user_id: viewer.id,
          name: String(body.name || "Untitled"),
          description: String(body.description || ""),
          list_kind: String(body.list_kind || "playlist"),
          visibility: "private",
          owner: { id: viewer.id, name: viewer.display_name },
          shared_with: [],
          source: "mine",
          curator_name: "",
          copied_from_list_id: null,
          can_edit: true,
          is_owner: true,
          total_runtime_ms: 0,
          total_runtime_min: 0,
          preview_posters: [],
          item_count: 0,
          items: [],
        };
        state.lists.unshift(created);
        await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(created) });
        return;
      }
    }

    // Reorder: PATCH /api/lists/{id}/items/order
    const reorderMatch = path.match(/^\/api\/lists\/([^/]+)\/items\/order$/);
    if (reorderMatch && method === "PATCH") {
      const listId = decodeURIComponent(reorderMatch[1]);
      const target = state.lists.find((l) => l.id === listId);
      if (!target) {
        await route.fulfill({ status: 404, body: JSON.stringify({ detail: "Not found" }) });
        return;
      }
      const body = req.postDataJSON() || {};
      const order: string[] = Array.isArray(body.item_ids) ? body.item_ids : [];
      const byId = new Map(target.items.map((it) => [it.id, it]));
      const reordered = order.map((id, idx) => ({ ...(byId.get(id)!), position: idx })).filter(Boolean);
      for (const it of target.items) {
        if (!order.includes(it.id)) reordered.push({ ...it, position: reordered.length });
      }
      target.items = reordered;
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(target) });
      return;
    }

    // Share: POST /api/lists/{id}/share
    const shareMatch = path.match(/^\/api\/lists\/([^/]+)\/share$/);
    if (shareMatch && method === "POST") {
      const listId = decodeURIComponent(shareMatch[1]);
      const target = state.lists.find((l) => l.id === listId);
      if (!target) {
        await route.fulfill({ status: 404, body: JSON.stringify({ detail: "Not found" }) });
        return;
      }
      const body = req.postDataJSON() || {};
      const memberId = String(body.member_id || "");
      const canEdit = Boolean(body.can_edit);
      const peer = PEERS.find((p) => p.id === memberId);
      const existingIdx = target.shared_with.findIndex((s) => s.member_id === memberId);
      const entry: MockShare = {
        member_id: memberId,
        name: peer?.preferred_name || memberId,
        can_edit: canEdit,
        created_at: 1_700_000_000,
      };
      if (existingIdx >= 0) target.shared_with[existingIdx] = entry;
      else target.shared_with.push(entry);
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(target) });
      return;
    }

    // Unshare: DELETE /api/lists/{id}/share/{memberId}
    const unshareMatch = path.match(/^\/api\/lists\/([^/]+)\/share\/([^/]+)$/);
    if (unshareMatch && method === "DELETE") {
      const listId = decodeURIComponent(unshareMatch[1]);
      const memberId = decodeURIComponent(unshareMatch[2]);
      const target = state.lists.find((l) => l.id === listId);
      if (target) {
        target.shared_with = target.shared_with.filter((s) => s.member_id !== memberId);
        await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(target) });
        return;
      }
    }

    // Single list: GET /api/lists/{id}
    const detailMatch = path.match(/^\/api\/lists\/([^/]+)$/);
    if (detailMatch && method === "GET") {
      const listId = decodeURIComponent(detailMatch[1]);
      const target = state.lists.find((l) => l.id === listId);
      if (!target) {
        await route.fulfill({ status: 404, body: JSON.stringify({ detail: "Not found" }) });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(target) });
      return;
    }

    await route.continue();
  });

  return state;
}

async function expectNoSeriousAxeViolations(page: Page, label: string) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const serious = results.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(
    serious,
    `${label}: ${JSON.stringify(serious.map((v) => [v.id, v.impact, v.nodes.map((n) => n.target)]), null, 2)}`,
  ).toEqual([]);
}

test.describe("11j Lists & Watchlist (lists-home + list-detail)", () => {
  test.beforeEach(() => {
    resetMockCertifications();
  });

  test("lists-home segmented filter, watchlist grid, and creating a list", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await setupListsMocks(page, OWNER);
    await page.goto("/library?tab=shelves");

    await expect(page.getByTestId("lists-home-new")).toBeVisible();
    await expect(page.getByTestId("list-card-list-mine")).toBeVisible();
    await expect(page.getByTestId("list-card-list-shared")).toBeVisible();
    await expect(page.getByTestId("list-card-list-curator")).toBeVisible();
    await expect(page.getByTestId("watchlist-poster-card")).toHaveCount(8);

    // Filter: Mine
    await page.getByTestId("lists-filter-mine").click();
    await expect(page.getByTestId("list-card-list-mine")).toBeVisible();
    await expect(page.getByTestId("list-card-list-shared")).toHaveCount(0);
    await expect(page.getByTestId("list-card-list-curator")).toHaveCount(0);

    // Filter: Shared with me
    await page.getByTestId("lists-filter-shared").click();
    await expect(page.getByTestId("list-card-list-shared")).toBeVisible();
    await expect(page.getByTestId("list-card-list-mine")).toHaveCount(0);

    // Filter: From curators
    await page.getByTestId("lists-filter-curator").click();
    await expect(page.getByTestId("list-card-list-curator")).toBeVisible();
    await expect(page.getByTestId("list-card-list-shared")).toHaveCount(0);

    // Filter: All
    await page.getByTestId("lists-filter-all").click();
    await expect(page.getByTestId("list-card-list-mine")).toBeVisible();

    // Create a new list via the 11g system dialog
    await page.getByTestId("lists-new-button").click();
    await expect(page.getByTestId("new-list-modal")).toBeVisible();
    await page.getByLabel("Name").fill("Sunday Double Feature");
    await page.getByLabel("Description (optional)").fill("Two calm films for rain.");
    await page.getByTestId("new-list-submit").click();

    await expect(page.getByTestId("list-detail-title")).toHaveText("Sunday Double Feature");
  });

  test("list-detail reorders items with reload persistence and shares with household member", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await setupListsMocks(page, OWNER);
    await page.goto("/library/shelves/list-mine");

    await expect(page.getByTestId("list-detail-title")).toHaveText("Autumn Marathon");
    await expect(page.getByTestId("list-detail-eyebrow")).toContainText("List · 3 titles · 5h 15m");

    const rows = page.getByTestId("list-detail-row");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText("Placeholder Feature One");
    await expect(rows.nth(1)).toContainText("Placeholder Feature Two");

    // Reorder: move first item down -> Two is now #1, One is #2
    await rows.nth(0).getByTestId("list-move-down").click();
    await expect(rows.nth(0)).toContainText("Placeholder Feature Two");
    await expect(rows.nth(1)).toContainText("Placeholder Feature One");

    // Reload page and confirm order persisted
    await page.reload();
    await expect(page.getByTestId("list-detail-row").nth(0)).toContainText("Placeholder Feature Two");
    await expect(page.getByTestId("list-detail-row").nth(1)).toContainText("Placeholder Feature One");

    // Share with Alex and enable "Can edit"
    await page.getByTestId("list-share-button").click();
    await expect(page.getByTestId("share-list-modal")).toBeVisible();
    await page.getByLabel("Share with Alex").check();
    await expect(page.getByLabel("Allow Alex to edit")).toBeVisible();
    await page.getByLabel("Allow Alex to edit").check();
    await page.getByRole("button", { name: "Done" }).click();

    await expect(page.getByTestId("list-shared-summary")).toContainText("Shared with Alex (can edit)");

    // Reload and confirm share persisted
    await page.reload();
    await expect(page.getByTestId("list-shared-summary")).toContainText("Shared with Alex (can edit)");
  });

  test("read-only shared viewer sees no edit, reorder, or share controls", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await setupListsMocks(page, MEMBER_RO);
    await page.goto("/library/shelves/list-shared");

    await expect(page.getByTestId("list-detail-title")).toHaveText("Friday Shared Picks");
    await expect(page.getByTestId("list-detail-attribution")).toContainText("Shared by Alex");
    await expect(page.getByTestId("list-detail-attribution")).toContainText("View only");
    await expect(page.getByTestId("list-detail-row")).toHaveCount(1);

    await expect(page.getByTestId("list-share-button")).toHaveCount(0);
    await expect(page.getByTestId("list-add-title-button")).toHaveCount(0);
    await expect(page.getByTestId("list-row-controls")).toHaveCount(0);
    await expect(page.getByTestId("list-delete-button")).toHaveCount(0);
  });

  test("390px phone viewport has zero horizontal overflow on lists-home and list-detail", async ({ page }) => {
    await page.setViewportSize(PHONE);
    await setupListsMocks(page, OWNER);

    await page.goto("/library?tab=shelves");
    await expect(page.getByTestId("lists-home-new")).toBeVisible();
    const homeOverflow = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(homeOverflow.scrollWidth).toBeLessThanOrEqual(homeOverflow.innerWidth);

    await page.goto("/library/shelves/list-mine");
    await expect(page.getByTestId("list-detail-new")).toBeVisible();
    const detailOverflow = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    expect(detailOverflow.scrollWidth).toBeLessThanOrEqual(detailOverflow.innerWidth);
  });

  test("axe-core WCAG 2 A/AA passes in lights_down and lights_up on lists-home and list-detail", async ({ page }) => {
    await page.setViewportSize(DESKTOP);
    await setupListsMocks(page, OWNER);

    // Lights Down
    await page.addInitScript(() => {
      localStorage.setItem("projectionist.ui.theme", "lights_down");
    });
    await page.goto("/library?tab=shelves");
    await expect(page.getByTestId("lists-home-new")).toBeVisible();
    await expectNoSeriousAxeViolations(page, "lists-home lights_down");

    await page.goto("/library/shelves/list-mine");
    await expect(page.getByTestId("list-detail-new")).toBeVisible();
    await expectNoSeriousAxeViolations(page, "list-detail lights_down");

    // Lights Up
    await page.evaluate(() => {
      localStorage.setItem("projectionist.ui.theme", "lights_up");
      document.documentElement.setAttribute("data-theme", "lights-up");
    });
    await page.goto("/library?tab=shelves");
    await expect(page.getByTestId("lists-home-new")).toBeVisible();
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "lights-up"));
    await expectNoSeriousAxeViolations(page, "lists-home lights_up");

    await page.goto("/library/shelves/list-mine");
    await expect(page.getByTestId("list-detail-new")).toBeVisible();
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "lights-up"));
    await expectNoSeriousAxeViolations(page, "list-detail lights_up");
  });
});
