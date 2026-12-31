/**
 * Household playback lives in Admin. Profile keeps personal prefs.
 * Mocked e2e on :8799. Owner sees the controls; a member does not.
 */
import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";

const SAMPLE_REPORT = {
  days: 7,
  clients: {
    appletv: {
      plays: 4,
      ttff_p50_ms: 1800,
      ttff_p95_ms: 4200,
      seek_p50_ms: 600,
      seek_p95_ms: 1500,
      stalls_per_hour: 0.5,
      plex_share: 0.25,
      wrong_start_count: 2,
    },
    web: {
      plays: 2,
      ttff_p50_ms: 900,
      ttff_p95_ms: 1200,
      seek_p50_ms: null,
      seek_p95_ms: null,
      stalls_per_hour: 0,
      plex_share: 0,
      wrong_start_count: 0,
    },
  },
  top_fallback_titles: [
    { rating_key: "rk-1", title: "Sample Feature", count: 3, reason: "no_audio" },
  ],
};

async function mockPlaybackReport(page: import("@playwright/test").Page, body: unknown) {
  await page.route("**/api/admin/playback/report**", async (route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
  });
}

async function mockHouseholdPlaybackApis(page: import("@playwright/test").Page) {
  await mockPlaybackReport(page, { days: 7, clients: {}, top_fallback_titles: [] });
  await page.route("**/api/playback/playability**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        running: false,
        profiles: [],
        message: "No playability report yet.",
      }),
    });
  });
  await page.route("**/api/playback/copies**", async (route) => {
    if (route.request().method() === "PUT") {
      const body = route.request().postDataJSON() as { overnight?: boolean; budget_gib?: number };
      if (Number(body.budget_gib) <= 0) {
        await route.fulfill({
          status: 400,
          contentType: "application/json",
          body: JSON.stringify({ detail: "The disk budget has to be greater than zero." }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          overnight: Boolean(body.overnight),
          budget_bytes: Math.round(Number(body.budget_gib || 200) * 1024 * 1024 * 1024),
          used_bytes: 0,
          queue: [],
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        overnight: false,
        budget_bytes: 200 * 1024 * 1024 * 1024,
        used_bytes: 0,
        queue: [],
      }),
    });
  });
  await page.route("**/api/playback/engine-setting", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ play_through_projectionist: true }),
    });
  });
  await page.route("**/api/network/public-base-url", async (route) => {
    const body = route.request().postDataJSON() as { public_base_url?: string };
    const value = String(body.public_base_url || "");
    if (value.includes(" ") || value.includes("<") || value.includes("?")) {
      await route.fulfill({
        status: 400,
        contentType: "application/json",
        body: JSON.stringify({ detail: "That address is not an origin." }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ public_base_url: value }),
    });
  });
  await page.route("**/api/engagement/summary", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ badges: [], challenges: [] }),
    });
  });
}

test.describe("Household playback", () => {
  test.beforeEach(async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockHouseholdPlaybackApis(page);
  });

  test("owner names a proxy that is passing visitors on", async ({ page }) => {
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner", default_page: "explore" });
    const saves: unknown[] = [];
    await page.route("**/api/network/proxy", async (route) => {
      const put = route.request().method() === "PUT";
      if (put) saves.push(route.request().postDataJSON());
      await route.fulfill({
        json: put
          ? { kind: "forwarded", addresses: ["172.18.0.5"], from_env: false, unrecognised: null }
          : { kind: "none", addresses: [], from_env: false, unrecognised: { address: "172.18.0.5", kind: "forwarded" } },
      });
    });
    await page.goto("/admin/playback#proxy");
    await expect(page).toHaveURL(/\/admin\/system\/network/);
    await expect(page.getByTestId("proxy-note")).toContainText("172.18.0.5");
    await expect(page.getByTestId("proxy-kind")).toHaveValue("forwarded");
    await expect(page.getByTestId("proxy-address")).toHaveValue("172.18.0.5");
    await page.getByTestId("proxy-save").click();
    await expect(page.getByTestId("proxy-note")).toContainText("sign-in limits");
    expect(saves).toEqual([{ kind: "forwarded", addresses: ["172.18.0.5"] }]);
    await page.getByTestId("proxy-kind").selectOption("none");
    await expect(page.getByTestId("proxy-address")).toHaveCount(0);
  });

  test("owner sees household controls in admin and only personal prefs on Profile", async ({ page }) => {
    await mockFeatures(page, {
      multi_user_enabled: true,
      play_through_projectionist: false,
    });
    await page.route("**/api/features", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          features: {
            multi_user_enabled: true,
            play_through_projectionist: false,
            llm_configured: true,
          },
          addresses: { away: "" },
          auth_methods: ["plex"],
          auth: { mode: "plex", plex_login_enabled: true },
        }),
      });
    });
    await mockAuthUser(page, {
      id: "owner-1",
      display_name: "Household Owner",
      role: "owner",
      default_page: "explore",
    });

    await page.goto("/admin/playback");
    await expect(page).toHaveURL(/\/admin\/watching\/how-it-plays/);
    await expect(page.getByTestId("household-playback")).toBeVisible();
    await expect(page.getByRole("heading", { name: "How it plays", level: 2 })).toBeVisible();
    await expect(page.getByTestId("admin-nav-area-watching")).toBeVisible();
    await expect(page.getByTestId("admin-nav-how-it-plays")).toBeVisible();
    await expect(page.getByTestId("play-through-projectionist")).toBeVisible();
    await expect(page.getByTestId("play-through-household-note")).toHaveText(
      "This affects everyone in the household.",
    );
    await expect(page.getByTestId("away-address")).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Library playability", level: 4 })).toHaveCount(0);
    await expect(page.getByRole("heading", { name: "Copies beside your files", level: 4 })).toHaveCount(0);

    await page.goto("/admin/system/network");
    await expect(page.getByTestId("away-address")).toBeVisible();

    await page.goto("/admin/watching/playability");
    await expect(page.getByRole("heading", { name: "Library playability", level: 4 })).toBeVisible();

    await page.goto("/admin/watching/copies");
    await expect(page.getByRole("heading", { name: "Copies beside your files", level: 4 })).toBeVisible();
    await expect(page.getByLabel("Output folder")).toHaveCount(0);
    const overnight = page.getByRole("switch", { name: "Make copies overnight" });
    await expect(overnight).not.toBeChecked();
    await expect(page.getByLabel("Disk budget (GiB)")).toBeVisible();

    await page.getByTestId("copies-overnight").locator("label").click();
    await expect(overnight).toBeChecked();
    await page.getByLabel("Disk budget (GiB)").fill("0");
    await page.getByTestId("copies-save").click();
    await expect(page.getByTestId("copies-error")).toHaveText("The disk budget has to be greater than zero.");

    await page.goto("/admin/watching/how-it-plays");
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(page.getByTestId("play-through-household-note")).toBeVisible();
    await page.setViewportSize({ width: 1280, height: 800 });

    await page.goto("/settings/watching");
    await expect(page.getByTestId("settings-playback")).toBeVisible();
    await expect(page.getByTestId("pause-when-backgrounded")).toBeVisible();
    await expect(page.getByTestId("font-size-fieldset")).toBeVisible();
    await expect(page.getByTestId("default-page-fieldset")).toBeVisible();
    await expect(page.getByTestId("play-through-projectionist")).toHaveCount(0);
    await expect(page.getByTestId("away-address")).toHaveCount(0);
    await expect(page.getByTestId("playability-report")).toHaveCount(0);
    await expect(page.getByTestId("copies-ahead")).toHaveCount(0);
  });

  test("owner sees how playback is going, per device", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
    await mockPlaybackReport(page, SAMPLE_REPORT);
    await page.goto("/admin/watching/how-it-plays");
    const card = page.getByTestId("playback-report");
    await expect(card.getByText("How playback is going")).toBeVisible();
    const tv = page.getByTestId("playback-report-row-appletv");
    await expect(tv).toContainText("Apple TV");
    await expect(tv).toContainText("1.8 s / 4.2 s");
    await expect(tv).toContainText("0.6 s");
    await expect(tv).toContainText("0.5");
    await expect(tv).toContainText("25%");
    await expect(page.getByTestId("playback-report-clients").locator("th", { hasText: "Wrong start" })).toBeVisible();
    await expect(tv.locator("td").nth(8)).toHaveText("2");
    await expect(page.getByTestId("playback-report-clients").locator("th", { hasText: "Pre-roll" })).toBeVisible();
    await expect(page.getByTestId("playback-report-row-web")).toContainText("Web");
    await expect(page.getByTestId("playback-report-row-mac")).toHaveCount(0);
    await expect(page.getByTestId("playback-report-fallbacks")).toContainText("Sample Feature");
    await expect(page.getByTestId("playback-report-fallbacks")).toContainText("No audio");
  });

  test("playback report says so when nothing was played", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
    await page.goto("/admin/watching/how-it-plays");
    await expect(page.getByTestId("playback-report-empty")).toHaveText("No plays recorded yet.");
  });

  test("an old Profile playback anchor lands on Watching → How it plays", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await page.route("**/api/features", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          features: { multi_user_enabled: true, llm_configured: true },
          addresses: { away: "https://films.example" },
          auth_methods: ["plex"],
          auth: { mode: "plex", plex_login_enabled: true },
        }),
      });
    });
    await mockAuthUser(page, {
      id: "owner-1",
      display_name: "Household Owner",
      role: "owner",
    });

    await page.goto("/settings/profile#playback");
    await expect(page).toHaveURL(/\/admin\/watching\/how-it-plays$/);
    await expect(page.getByTestId("household-playback")).toBeVisible();
    await expect(page.getByTestId("play-through-household-note")).toBeVisible();

    await page.goto("/settings/profile/playback");
    await expect(page).toHaveURL(/\/admin\/watching\/how-it-plays$/);
  });

  test("a member does not see household playback controls", async ({ page }) => {
    await mockFeatures(page, { multi_user_enabled: true });
    await page.route("**/api/features", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          features: { multi_user_enabled: true, llm_configured: true },
          addresses: { away: "https://films.example" },
          auth_methods: ["plex"],
          auth: { mode: "plex", plex_login_enabled: true },
        }),
      });
    });
    await mockAuthUser(page, {
      id: "member-1",
      display_name: "Household Member",
      role: "member",
      default_page: "explore",
    });

    await page.goto("/settings/watching");
    await expect(page.getByTestId("settings-playback")).toBeVisible();
    await expect(page.getByTestId("pause-when-backgrounded")).toBeVisible();
    await expect(page.getByTestId("font-size-fieldset")).toBeVisible();
    await expect(page.getByTestId("default-page-fieldset")).toBeVisible();
    await expect(page.getByTestId("play-through-projectionist")).toHaveCount(0);
    await expect(page.getByTestId("away-address")).toHaveCount(0);
    await expect(page.getByTestId("playability-report")).toHaveCount(0);
    await expect(page.getByTestId("copies-ahead")).toHaveCount(0);
    await expect(page.getByTestId("household-playback")).toHaveCount(0);

    await page.goto("/admin/playback");
    await expect(page).toHaveURL(/\/settings/);
    await expect(page.getByTestId("household-playback")).toHaveCount(0);
    await expect(page.getByTestId("play-through-projectionist")).toHaveCount(0);

    await page.goto("/settings/profile#playback");
    await expect(page.getByTestId("household-playback")).toHaveCount(0);
    await expect(page.getByTestId("play-through-projectionist")).toHaveCount(0);
  });
});
