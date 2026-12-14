import { expect, test } from "@playwright/test";
import { mockAuthUser, mockCuratorApis, mockFeatures, mockSetupStatus, resetMockCertifications } from "./fixtures/api-mocks";
import { completeOnboardingViaApi } from "./fixtures/helpers";

test.describe("Admin Access and Youth board layouts", () => {
  test.beforeEach(async ({ page, request }) => {
    resetMockCertifications();
    await completeOnboardingViaApi(request);
    await mockCuratorApis(page);
    await mockSetupStatus(page, { onboardingComplete: true, radarrOk: true, sonarrOk: true });
    await mockFeatures(page, { multi_user_enabled: true });
    await mockAuthUser(page, { id: "owner-1", display_name: "Household Owner", role: "owner" });
    await page.setViewportSize({ width: 1440, height: 900 });
  });

  test("Access renders allowed methods, new invite, requests table, and creates an invite", async ({
    page,
  }) => {
    const now = Math.floor(Date.now() / 1000);
    let createdPayload: Record<string, unknown> | null = null;
    await page.route("**/api/admin/access-requests", (route) =>
      route.fulfill({
        json: {
          items: [
            {
              id: "req-1",
              status: "pending",
              display_name: "Sam Guest",
              email: "sam@example.com",
              message: "Plex friend asking for access",
              created_at: now - 600,
            },
          ],
        },
      }),
    );
    await page.route("**/api/admin/invites", async (route) => {
      if (route.request().method() === "POST") {
        createdPayload = route.request().postDataJSON() as Record<string, unknown>;
        await route.fulfill({
          json: {
            id: "inv-new",
            join_path: "/join?token=abc123",
            emailed: false,
          },
        });
        return;
      }
      await route.fulfill({
        json: {
          items: [
            {
              id: "inv-1",
              status: "pending",
              role: "member",
              is_youth: true,
              email: "kit@example.com",
              allowed_methods: ["plex"],
              expires_at: now + 86400,
            },
          ],
        },
      });
    });

    await page.goto("/admin/access");
    await expect(page.getByTestId("access-requests-page")).toBeVisible();
    await expect(page.getByTestId("access-methods-card")).toBeVisible();
    await expect(page.getByTestId("access-request-req-1")).toContainText("Sam Guest");
    await expect(page.getByTestId("invite-inv-1")).toContainText("kit@example.com");

    // Toggle Youth mode and turn off local method, then create an invite.
    await page.getByTestId("invite-create-method-local").click();
    await page.getByTestId("invite-create-youth").click();
    await page.getByTestId("invite-create-email").fill("alex@example.com");
    await page.getByTestId("invite-create-submit").click();

    await expect(page.getByTestId("access-join-link-input")).toHaveValue(/\/join\?token=abc123/);
    expect(createdPayload).toMatchObject({
      role: "member",
      is_youth: true,
      email: "alex@example.com",
    });
    expect((createdPayload as { allowed_methods?: string[] })?.allowed_methods).not.toContain("local");
  });

  test("Youth renders accounts table, saves rules and Weather headlines toggle, and reviews memory", async ({
    page,
  }) => {
    const savedSettings: Record<string, unknown>[] = [];
    let weatherYouthSaved: boolean | null = null;

    await page.route("**/api/users", (route) =>
      route.fulfill({
        json: {
          items: [
            { id: "owner-1", display_name: "Owner", is_youth: false },
            { id: "youth-1", display_name: "Kit", is_youth: true, curator_name: "Pip" },
          ],
        },
      }),
    );
    await page.route("**/api/users/youth-1/memory", (route) =>
      route.fulfill({
        json: {
          memory_enabled: true,
          notes: [{ id: "n1", kind: "taste", text: "Likes animated adventures." }],
        },
      }),
    );
    await page.route("**/api/settings", async (route) => {
      if (route.request().method() === "PUT") {
        savedSettings.push(route.request().postDataJSON() as Record<string, unknown>);
        await route.fulfill({ json: { ok: true } });
        return;
      }
      await route.fulfill({
        json: {
          plex_url: "http://plex.example:32400",
          youth: { max_content_rating: "PG", memory_enabled: false },
        },
      });
    });
    await page.route("**/api/admin/live/weather", async (route) => {
      if (route.request().method() === "PUT") {
        const body = route.request().postDataJSON() as { youth_headlines?: boolean };
        weatherYouthSaved = Boolean(body?.youth_headlines);
        await route.fulfill({
          json: { headlines_enabled: true, youth_headlines: weatherYouthSaved },
        });
        return;
      }
      await route.fulfill({
        json: { headlines_enabled: true, youth_headlines: false },
      });
    });

    await page.goto("/admin/youth");
    await expect(page.getByTestId("youth-review-page")).toBeVisible();
    await expect(page.getByTestId("youth-account-row-youth-1")).toContainText("Kit");
    await expect(page.getByTestId("youth-account-row-youth-1")).toContainText("Pip");

    // Coming soon switches stay disabled and visually muted (not bright amber).
    const memoryToggle = page.getByTestId("youth-memory-toggle");
    const askApprovalToggle = page.getByTestId("youth-ask-approval-toggle");
    const liveChannelsToggle = page.getByTestId("youth-live-channels-toggle");
    const weatherToggle = page.getByTestId("youth-weather-headlines-toggle");

    await expect(askApprovalToggle).toBeDisabled();
    await expect(askApprovalToggle).toHaveAttribute("aria-checked", "false");
    await expect(liveChannelsToggle).toBeDisabled();
    await expect(liveChannelsToggle).toHaveAttribute("aria-checked", "false");

    const offBg = await memoryToggle.evaluate((el) => getComputedStyle(el).backgroundColor);
    const comingSoonBg = await askApprovalToggle.evaluate((el) => getComputedStyle(el).backgroundColor);
    const comingSoonOpacity = await askApprovalToggle.evaluate((el) => Number(getComputedStyle(el).opacity));
    expect(comingSoonBg).toBe(offBg);
    expect(comingSoonOpacity).toBeLessThan(0.6);

    // Toggle real Youth memory rule ON then OFF, verifying aria-checked, visual state, and full settings preservation.
    await expect(memoryToggle).toHaveAttribute("aria-checked", "false");
    await memoryToggle.click();
    await expect(memoryToggle).toHaveAttribute("aria-checked", "true");
    await expect.poll(() => savedSettings.length).toBeGreaterThan(0);
    expect(savedSettings[0]).toMatchObject({
      plex_url: "http://plex.example:32400",
      youth: { max_content_rating: "PG", memory_enabled: true },
    });
    await expect(memoryToggle).not.toHaveCSS("background-color", offBg);

    await memoryToggle.click();
    await expect(memoryToggle).toHaveAttribute("aria-checked", "false");
    await expect(memoryToggle).toHaveCSS("background-color", offBg);

    // Toggle real Weather headlines rule ON then OFF.
    await expect(weatherToggle).toHaveAttribute("aria-checked", "false");
    await weatherToggle.click();
    await expect(weatherToggle).toHaveAttribute("aria-checked", "true");
    await expect.poll(() => weatherYouthSaved).toBe(true);

    // Review Youth account memory notes.
    await page.getByTestId("youth-review-user-youth-1").click();
    await expect(page.getByTestId("youth-review-notes")).toContainText("Likes animated adventures.");
  });
});
