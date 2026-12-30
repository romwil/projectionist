import { expect, test } from "@playwright/test";
import { mockCuratorApis, mockServiceFailure, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin maintenance dashboard", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
  });

  test("shows overview when onboarding is complete", async ({ page }) => {
    await page.goto("/admin/overview");
    await page.getByTestId("household-health-hero").waitFor();
    await expect(page.getByRole("heading", { name: "Overview", level: 1 })).toBeVisible();
    await expect(page.getByTestId("owner-needs-attention")).toBeVisible();
    await expect(page.getByTestId("household-health-hero")).toBeVisible();
    await expect(page.getByTestId("wizard-nav")).toHaveCount(0);
    await expect(page.getByTestId("admin-rail")).toBeVisible();
    await expect(page.getByTestId("admin-layout")).toHaveAttribute("data-density", "compact");
  });

  test("/config redirects to admin", async ({ page }) => {
    await page.goto("/config");
    await expect(page).toHaveURL(/\/admin(\/home|\/overview)?$/);
  });

  test("can re-run onboarding wizard from overview", async ({ page }) => {
    await page.goto("/admin/overview");
    await page.getByTestId("household-health-hero").waitFor();
    await page.getByTestId("rerun-wizard").click();
    await expect(page.getByRole("heading", { name: "First-run setup" })).toBeVisible();
    await expect(page.getByTestId("wizard-nav")).toBeVisible();
  });

  test("shows LLM test controls on connections", async ({ page }) => {
    await page.goto("/admin/connections");
    await page.getByTestId("connection-open-llm").click();
    await expect(page.getByRole("button", { name: "Test connection" })).toBeVisible();
    await expect(page.getByTestId("certified-badge-llm")).toBeVisible();
  });

  test("secret show/hide works for typed drafts and stored reveals", async ({ page }) => {
    await page.goto("/admin/connections");
    await page.getByTestId("connection-open-llm").click();
    const secretInput = page.getByTestId("secret-input-llm_api_key");
    const toggle = page.getByTestId("secret-toggle-llm_api_key");

    await expect(secretInput).toBeVisible();
    await expect(secretInput).toHaveAttribute("type", "password");

    // When no draft and key is unset, Show stays hidden.
    // If a prior run left llm_api_key_set, Show may already be present — either path is fine.
    const initiallyVisible = await toggle.count();
    if (initiallyVisible === 0) {
      await secretInput.fill("sk-draft-for-reveal");
      await expect(toggle).toBeVisible();
      await toggle.click();
      await expect(secretInput).toHaveAttribute("type", "text");
      await expect(secretInput).toHaveValue("sk-draft-for-reveal");
      await toggle.click();
      await expect(secretInput).toHaveAttribute("type", "password");
      return;
    }

    // Configured (empty) field: Show fetches via /api/settings/secrets/reveal.
    await page.route("**/api/settings/secrets/reveal", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ field: "llm_api_key", value: "sk-stored-reveal" }),
      });
    });
    await toggle.click();
    await expect(secretInput).toHaveAttribute("type", "text");
    await expect(secretInput).toHaveValue("sk-stored-reveal");
    await toggle.click();
    await expect(secretInput).toHaveAttribute("type", "password");
  });

  test("persona and libraries live on their admin routes", async ({ page }) => {
    await page.goto("/admin/persona");
    await expect(page.getByTestId("persona-section")).toBeVisible();
    await expect(page.getByTestId("persona-preset-grid")).toBeVisible();

    await page.goto("/admin/libraries");
    await expect(page.getByTestId("libraries-hub-subnav")).toBeVisible();
    await expect(page.getByTestId("plex-library-mapping")).toBeVisible();

    await page.goto("/admin/advanced");
    await expect(page.getByTestId("advanced-settings")).toBeVisible();
    await expect(page.getByTestId("advanced-mcp")).toBeVisible();
  });

  test("Identify settings say a clip leaves the LAN and test does not rename", async ({ page }) => {
    await page.goto("/admin/libraries");
    await expect(page.getByRole("heading", { name: "Libraries", level: 1 })).toBeVisible();
    const identify = page.getByRole("region", { name: "Identify" });
    await identify.scrollIntoViewIfNeeded();
    await expect(identify.getByRole("heading", { name: "Identify", exact: true })).toBeVisible();
    await expect(identify.getByText(/clip leaves the LAN/i)).toBeVisible();
    await expect(identify.getByRole("button", { name: "Test Identify" })).toBeVisible();
    await expect(identify.getByRole("button", { name: "Save Identify settings" })).toBeVisible();
    await identify.getByRole("button", { name: "Test Identify" }).click();
    await expect(identify.getByRole("status")).toContainText(/does not rename files/i);
  });

  test("library sync card is on sync route", async ({ page }) => {
    await page.goto("/admin/sync");
    await expect(page.getByTestId("library-sync-card")).toBeVisible();
    await expect(page.getByTestId("library-sync-button")).toBeVisible();
    await expect(page.getByTestId("library-sync-card")).toContainText("Sync library");
    await expect(page.locator("body")).not.toContainText("(Phase 8)");
  });

  test("a failed Test says the key was not saved, and Save keeps it", async ({ page }) => {
    await mockServiceFailure(page, "fanart", "HTTP 401");
    await page.goto("/admin/connections");
    await page.getByTestId("connection-open-fanart").click();
    const input = page.getByTestId("secret-input-fanart_api_key");
    await input.fill("fanart-typed-key");
    await expect(page.getByTestId("connection-unsaved-fanart")).toBeVisible();

    const fanartCard = page.locator(".service-card", { has: input });
    await fanartCard.getByRole("button", { name: "Test" }).click();
    await expect(fanartCard).toContainText("Not saved: HTTP 401.");

    const put = page.waitForRequest(
      (req) => req.method() === "PUT" && new URL(req.url()).pathname === "/api/settings",
    );
    await page.getByTestId("connection-save-fanart").click();
    const body = (await put).postDataJSON() as Record<string, unknown>;
    expect(body.fanart_api_key).toBe("fanart-typed-key");
    await expect(fanartCard).toContainText("Saved. Test to check the connection.");
    await expect(page.getByTestId("connection-unsaved-fanart")).toHaveCount(0);
    await expect(input).toHaveValue("");
    await expect(input).toHaveAttribute("placeholder", "Configured (leave blank to keep)");
  });

  test("saving one card leaves another card's typing unsaved", async ({ page }) => {
    await page.goto("/admin/connections");
    await page.getByTestId("connection-open-tautulli").click();
    const tautulliUrl = page.getByPlaceholder("http://192.168.1.50:8181");
    const storedUrl = await tautulliUrl.inputValue();
    await tautulliUrl.fill("http://half-typed:8181");
    await page.getByTestId("secret-input-tautulli_api_key").fill("tautulli-typed-key");
    await page.getByTestId("connection-sheet-close").click();
    await page.getByTestId("connection-open-fanart").click();
    await page.getByTestId("secret-input-fanart_api_key").fill("fanart-typed-key");

    const put = page.waitForRequest(
      (req) => req.method() === "PUT" && new URL(req.url()).pathname === "/api/settings",
    );
    await page.getByTestId("connection-save-fanart").click();
    const body = (await put).postDataJSON() as Record<string, unknown>;
    expect(body.fanart_api_key).toBe("fanart-typed-key");
    expect(body.tautulli_url).toBe(storedUrl);
    expect(body.tautulli_api_key).toBe("");

    await expect(page.getByTestId("connection-unsaved-fanart")).toHaveCount(0);
    await page.getByTestId("connection-sheet-close").click();
    await page.getByTestId("connection-open-tautulli").click();
    await expect(page.getByTestId("connection-unsaved-tautulli")).toBeVisible();
    await expect(tautulliUrl).toHaveValue("http://half-typed:8181");
    await expect(page.getByTestId("secret-input-tautulli_api_key")).toHaveValue("tautulli-typed-key");
  });

  test("OMDb and TVDB keys have their own Save", async ({ page }) => {
    await page.goto("/admin/connections");
    await page.getByTestId("connection-open-research").click();
    await page.getByTestId("secret-input-omdb_api_key").fill("omdb-typed-key");
    await expect(page.getByTestId("connection-unsaved-research")).toBeVisible();
    const put = page.waitForRequest(
      (req) => req.method() === "PUT" && new URL(req.url()).pathname === "/api/settings",
    );
    await page.getByTestId("connection-save-research").click();
    const body = (await put).postDataJSON() as Record<string, unknown>;
    expect(body.omdb_api_key).toBe("omdb-typed-key");
    await expect(page.getByTestId("connection-unsaved-research")).toHaveCount(0);
  });

  test("OpenSubtitles diagnostics list each step", async ({ page }) => {
    let sent: Record<string, unknown> | null = null;
    await page.route("**/api/setup/opensubtitles/diagnostics", async (route) => {
      sent = route.request().postDataJSON() as Record<string, unknown>;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ok: false,
          steps: [
            { step: "API key", status: "ok", detail: "Using the key saved in Connections." },
            { step: "Key check", status: "ok", detail: "A key-only search answered." },
            {
              step: "Username",
              status: "warn",
              detail: "“will@example.com” (typed above) looks like an email address.",
            },
            { step: "Password", status: "ok", detail: "Set (typed above)." },
            {
              step: "Sign-in",
              status: "fail",
              detail: "OpenSubtitles signs in with your username, not your email address.",
            },
          ],
        }),
      });
    });
    await page.goto("/admin/connections");
    await page.getByTestId("connection-open-opensubtitles").click();
    const panel = page.getByTestId("os-diagnostics");
    await page.getByTestId("secret-input-opensubtitles_password").fill("typed-pass");
    await panel.getByTestId("os-diagnostics-run").click();
    const steps = panel.getByTestId("os-diagnostics-steps").locator("li");
    await expect(steps).toHaveCount(5);
    await expect(steps.nth(2)).toHaveAttribute("data-status", "warn");
    await expect(steps.nth(4)).toHaveAttribute("data-status", "fail");
    await expect(steps.nth(4)).toContainText("not your email address");
    expect(sent).not.toBeNull();
    expect((sent as unknown as Record<string, unknown>).opensubtitles_password).toBe("typed-pass");
  });
});

