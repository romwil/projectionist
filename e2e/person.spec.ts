import { test, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

// Placeholder names and titles only.
const PERSON = {
  tmdb_person_id: 7001,
  name: "Avery Placeholder",
  biography:
    "Avery Placeholder is a performer and filmmaker from a coastal town. They began on stage, moved to film in their twenties, and later directed a run of quiet dramas about families and weather. This biography is long enough to need the More control so the page can show four lines and then expand in place without leaving the page.",
  biography_url: "https://en.wikipedia.org/wiki/Avery_Placeholder",
  birthday: "1915-05-06",
  deathday: "1985-10-10",
  place_of_birth: "Harbor City",
  profile_url: "",
  known_for_department: "Acting",
  in_library_count: 4,
  filmography_total: 30,
  library_owned_pct: 13,
  beyond_count: 10,
  watched_count: 1,
  curator: { name: "Jules", accent: "#7cc4ff", initial: "J" },
  start_with: {
    rating_key: "rk-p2",
    media_type: "movie",
    title: "Second Feature",
    year: 1946,
    sentence: "Start with Second Feature (1946), which they directed.",
    seed_title: "Second Feature",
  },
  titles: [
    { media_type: "movie", title: "First Feature", year: 1940, tmdb_id: 9001, rating_key: "rk-p1", poster_url: "", department: "Acting", character: "Captain Reed", watched: true },
    { media_type: "movie", title: "Second Feature", year: 1946, tmdb_id: 9002, rating_key: "rk-p2", poster_url: "", department: "Directing", job: "Director", watched: false },
    { media_type: "movie", title: "Second Feature", year: 1946, tmdb_id: 9002, rating_key: "rk-p2", poster_url: "", department: "Acting", character: "The Mayor", watched: false },
    { media_type: "movie", title: "Third Feature", year: 1952, tmdb_id: 9003, rating_key: "rk-p3", poster_url: "", department: "Acting", character: "Ellis", watched: false },
    { media_type: "show", title: "Harbor Hours", year: 1960, tmdb_id: 9004, rating_key: "rk-p4", poster_url: "", department: "Acting", character: "Narrator", watched: false },
  ],
};

const BEYOND_ITEMS = Array.from({ length: 10 }, (_, i) => ({
  media_type: "movie",
  title: `Elsewhere ${i + 1}`,
  year: 1950 + i,
  tmdb_id: 9100 + i,
  in_library: false,
  in_radarr: i === 1,
  already_queued: i === 1,
  poster_url: "",
  role: i % 2 ? "Director" : "Dock Worker",
}));

async function stubPersonApis(
  page: Page,
  {
    person = PERSON as Record<string, any>,
    theme = "lights-down",
    onBeyond,
  }: {
    person?: Record<string, any>;
    theme?: "lights-down" | "lights-up";
    onBeyond?: () => void;
  } = {},
) {
  await page.addInitScript((t) => {
    window.localStorage.setItem("projectionist.ui_theme", t);
    document.documentElement.dataset.theme = t;
  }, theme);
  const user = {
    id: "u-owner",
    display_name: "Alex",
    role: "owner",
    autoconfirm_adds: false,
  };
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authenticated: true, multi_user_enabled: true, user }),
    }),
  );
  await page.route("**/api/features", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        multi_user_enabled: true,
        authenticated: true,
        user,
        request_path: "arr",
        features: { radarr_enabled: true, sonarr_enabled: true, seerr_enabled: false },
        capabilities: {},
      }),
    }),
  );
  await page.route("**/api/person/*/beyond", (route) => {
    onBeyond?.();
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ tmdb_person_id: 7001, total: BEYOND_ITEMS.length, returned: BEYOND_ITEMS.length, items: BEYOND_ITEMS }),
    });
  });
  await page.route(/\/api\/person\/\d+$/, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(person) }),
  );
  await page.route("**/api/actions/propose", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ confirmation_token: "tok-person-1", status: "pending" }),
    }),
  );
  await page.route("**/api/actions/confirm", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "executed" }) }),
  );
}

test.describe("Person detail", () => {
  test("head, stats, curator, role tabs and per-member watched badges", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    await stubPersonApis(page);
    await page.goto("/person/7001");
    await expect(page.getByTestId("pp-root")).toBeVisible();
    await expect(page.getByTestId("person-departments")).toHaveText("Actor · Director");
    await expect(page.getByTestId("person-facts")).toContainText("Born 1915, Harbor City");
    await expect(page.getByTestId("person-facts")).toContainText("Died 1985");
    await expect(page.getByTestId("person-stat-library")).toContainText("4");
    await expect(page.getByTestId("person-stat-watched")).toContainText("1");
    await expect(page.getByTestId("person-stat-director")).toContainText("as director");
    await expect(page.getByTestId("person-curator")).toContainText("where to start");
    await expect(page.getByTestId("person-curator")).toContainText("Second Feature");

    // Bio expands in place.
    const toggle = page.getByTestId("person-bio-toggle");
    await expect(toggle).toHaveText("More");
    await toggle.click();
    await expect(toggle).toHaveText("Less");
    // Wikipedia's text needs its credit.
    await expect(page.getByTestId("person-bio-source")).toHaveAttribute("href", PERSON.biography_url);

    // Role tabs: only roles with credits (no Writing here).
    await expect(page.getByTestId("person-role-all")).toBeVisible();
    await expect(page.getByTestId("person-role-cast")).toHaveText("Acting");
    await expect(page.getByTestId("person-role-director")).toHaveText("Directing");
    await expect(page.getByTestId("person-role-writer")).toHaveCount(0);
    await expect(page.getByTestId("person-title-card")).toHaveCount(4);
    await expect(page.getByTestId("person-watched-badge")).toHaveCount(1);
    await page.getByTestId("person-role-director").click();
    await expect(page.getByTestId("person-title-card")).toHaveCount(1);
    await expect(page.getByTestId("person-title-card")).toContainText("1946 · Director");

    // Posters render through the shared Poster component.
    await page.getByTestId("person-role-all").click();
    await expect(page.locator(".pp-grid .poster").first()).toBeVisible();
  });

  test("opens before the life story is here, and shows it when it comes", async ({ page }) => {
    await stubPersonApis(page);
    let asked = 0;
    await page.route(/\/api\/person\/\d+$/, (route) => {
      asked += 1;
      const late = asked === 1 ? { biography: "", biography_url: "", facts_pending: true } : { facts_pending: false };
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...PERSON, ...late }) });
    });
    await page.goto("/person/7001");
    await expect(page.getByTestId("person-title-card")).toHaveCount(4);
    await expect(page.getByTestId("person-bio-source")).toHaveCount(0);
    await expect(page.getByTestId("person-bio-source")).toBeVisible({ timeout: 10_000 });
    expect(asked).toBe(2);
  });

  test("Search beyond runs only on press, shows queue state and adds to queue", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    let hits = 0;
    await stubPersonApis(page, { onBeyond: () => (hits += 1) });
    await page.goto("/person/7001");
    await expect(page.getByTestId("person-beyond-card")).toContainText(
      "Avery Placeholder made 10 more titles that aren't in your collection",
    );
    await page.waitForTimeout(300);
    expect(hits).toBe(0);

    await page.getByTestId("person-beyond-run").click();
    await expect(page.getByTestId("person-beyond")).toBeVisible();
    expect(hits).toBe(1);
    await expect(page.getByTestId("person-beyond-card")).toHaveCount(0);
    await expect(page.getByTestId("person-beyond-card-item")).toHaveCount(8);
    await expect(page.getByTestId("person-beyond-in-queue")).toHaveCount(1);

    await page.getByTestId("person-beyond-show-all").click();
    await expect(page.getByTestId("person-beyond-card-item")).toHaveCount(10);

    const first = page.getByTestId("person-beyond-card-item").first();
    await first.getByTestId("person-beyond-add").click();
    await expect(first.getByTestId("person-beyond-in-queue")).toBeVisible();
    await expect(page.getByTestId("person-notice")).toContainText("Added");
  });

  test("Play something of theirs starts an unwatched library movie", async ({ page }) => {
    await stubPersonApis(page);
    await page.goto("/person/7001");
    await page.getByTestId("person-play-something").click();
    await expect(page).toHaveURL(/\/watch\/rk-p(2|3)/);
  });

  test("nothing in the library keeps today's copy and offers Search beyond", async ({ page }) => {
    await stubPersonApis(page, {
      person: { ...PERSON, titles: [], in_library_count: 0, watched_count: 0, start_with: null },
    });
    await page.goto("/person/7001");
    await expect(page.getByTestId("person-library-empty")).toContainText(
      "Their biography is here, but nothing in your shelves is credited to them yet.",
    );
    await expect(page.getByTestId("person-beyond-card")).toBeVisible();
    await expect(page.getByTestId("person-curator")).toHaveCount(0);
    await expect(page.getByTestId("person-play-something")).toHaveCount(0);
  });

  test("no TMDB connection: no Search beyond card", async ({ page }) => {
    await stubPersonApis(page, { person: { ...PERSON, beyond_count: null } });
    await page.goto("/person/7001");
    await expect(page.getByTestId("pp-root")).toBeVisible();
    await expect(page.getByTestId("person-beyond-card")).toHaveCount(0);
  });

  test("phone layout: 3-column grid, no horizontal overflow", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await stubPersonApis(page);
    await page.goto("/person/7001");
    await expect(page.getByTestId("pp-root")).toBeVisible();
    const cols = await page
      .locator(".pp-grid")
      .first()
      .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
    expect(cols).toBe(3);
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);
  });

  test("passes WCAG 2.1 AA axe audits (dark, Lights Up, phone)", async ({ page }) => {
    const cases = [
      { name: "dark-1440", width: 1440, height: 1000, theme: "lights-down" as const },
      { name: "light-1440", width: 1440, height: 1000, theme: "lights-up" as const },
      { name: "dark-390", width: 390, height: 844, theme: "lights-down" as const },
    ];
    for (const c of cases) {
      await page.setViewportSize({ width: c.width, height: c.height });
      await stubPersonApis(page, { theme: c.theme });
      await page.goto("/person/7001");
      await expect(page.getByTestId("pp-root")).toBeVisible();
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
        .analyze();
      const serious = results.violations.filter(
        (v) => v.impact === "serious" || v.impact === "critical",
      );
      expect(serious, `${c.name}: ${JSON.stringify(serious, null, 2)}`).toEqual([]);
    }
  });
});
