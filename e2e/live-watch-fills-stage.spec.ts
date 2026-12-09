/**
 * Live Watch fills the stage: after Guide → Watch, the picture covers the stage,
 * nothing paints over its centre, and the video frame is not blank.
 * Mocked e2e on :8799 with a local fixture clip; no household server.
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "./fixtures/api-mocks";

const CLIP = readFileSync(
  path.join(__dirname, "fixtures/media/live-fixture.webm"),
);

async function mockTune(page: Page) {
  await page.route("**/e2e-fixture/live.webm*", async (route) => {
    await route.fulfill({ status: 200, contentType: "video/webm", body: CLIP });
  });
  await page.route("**/api/live-channels/tune", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        is_flex: false,
        stream_url: "/e2e-fixture/live.webm",
        playback_kind: "progressive",
        offset_ms: 0,
        source: "projectionist",
      }),
    });
  });
}

/** What is on screen at the stage: geometry, what's on top, and whether the frame paints. */
async function measure(page: Page) {
  return page.evaluate(() => {
    const video = document.querySelector<HTMLVideoElement>(
      "[data-testid='live-player-video']",
    );
    const slot = document.querySelector<HTMLElement>(
      "[data-testid='live-player-slot']",
    );
    const root = document.querySelector<HTMLElement>(
      "[data-testid='live-page']",
    );
    const v = video?.getBoundingClientRect();
    const s = slot?.getBoundingClientRect();
    const cx = s ? s.left + s.width / 2 : 0;
    const cy = s ? s.top + s.height / 2 : 0;
    const top = document.elementFromPoint(cx, cy) as HTMLElement | null;
    const shell = video?.closest("[data-testid='live-player-slot']");
    let painted = false;
    if (video && video.videoWidth > 0) {
      const canvas = document.createElement("canvas");
      canvas.width = 32;
      canvas.height = 18;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.drawImage(video, 0, 0, 32, 18);
        const data = ctx.getImageData(0, 0, 32, 18).data;
        let sum = 0;
        for (let i = 0; i < data.length; i += 4)
          sum += data[i] + data[i + 1] + data[i + 2];
        painted = sum > 1000;
      }
    }
    const overlap =
      v && s
        ? Math.max(0, Math.min(v.right, s.right) - Math.max(v.left, s.left)) *
          Math.max(0, Math.min(v.bottom, s.bottom) - Math.max(v.top, s.top))
        : 0;
    return {
      mode: root?.dataset.mode,
      rootClass: root?.className || "",
      slotClass: slot?.className || "",
      videoBox: v
        ? [
            Math.round(v.left),
            Math.round(v.top),
            Math.round(v.width),
            Math.round(v.height),
          ]
        : null,
      slotBox: s
        ? [
            Math.round(s.left),
            Math.round(s.top),
            Math.round(s.width),
            Math.round(s.height),
          ]
        : null,
      cover: s && s.width * s.height > 0 ? overlap / (s.width * s.height) : 0,
      topAtCentre: top
        ? `${top.tagName.toLowerCase()}.${String(top.className || "")
            .split(" ")
            .join(".")}[${top.dataset.testid || ""}]`
        : "",
      insidePlayer: Boolean(
        top && shell && (shell.contains(top) || top === shell),
      ),
      painted,
      videoReady: video ? video.readyState : -1,
    };
  });
}

const VIEWPORTS = [
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
];

for (const viewport of VIEWPORTS) {
  test.describe(`Live Watch fills the stage, ${viewport.width}x${viewport.height}`, () => {
    test.use({ viewport });

    test.beforeEach(async ({ page }) => {
      resetMockCertifications();
      await mockCuratorApis(page);
      await mockFeatures(page, {
        live_channels_enabled: true,
        live_channels_ready: true,
        user: {
          id: "owner-1",
          display_name: "Owner",
          role: "owner",
        },
      });
      await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
      await mockTune(page);
    });

      async function expectFilled(page: Page, label: string) {
        await expect(page.getByTestId("live-page")).toHaveAttribute(
          "data-mode",
          "watch",
          { timeout: 10_000 },
        );
        await page.waitForTimeout(1000);
        const early = await measure(page);
        await page.waitForTimeout(4000);
        const late = await measure(page);
        expect(
          early.videoReady,
          `${label}: the clip loaded`,
        ).toBeGreaterThanOrEqual(2);
        expect(
          late.cover,
          `${label}: video covers the stage`,
        ).toBeGreaterThanOrEqual(0.95);
        expect(
          late.insidePlayer,
          `${label}: ${late.topAtCentre} paints over the stage centre`,
        ).toBe(true);
        expect(late.painted, `${label}: the frame is not blank`).toBe(true);
      }

      test("Guide → Watch → Guide → back to fullscreen", async ({ page }) => {
        await page.goto("/live?mode=guide");
        await expect(page.getByTestId("live-guide")).toBeVisible({
          timeout: 20_000,
        });
        await page.getByTestId("live-guide-preview-watch").click();
        await expectFilled(page, "preview watch");
        await page.keyboard.press("g");
        await expect(page.getByTestId("live-page")).toHaveAttribute(
          "data-mode",
          "guide",
          { timeout: 10_000 },
        );
        await page.waitForTimeout(1000);
        await page.getByTestId("live-guide-preview-back").click();
        await expectFilled(page, "back to fullscreen");
      });

      test("Watch from a programme cell", async ({ page }) => {
        await page.goto("/live?mode=guide");
        await expect(page.getByTestId("live-guide")).toBeVisible({
          timeout: 20_000,
        });
        const cell = page.getByTestId("live-guide-cell").first();
        await cell.click();
        await page.getByTestId("live-guide-preview-watch").click();
        await expectFilled(page, "cell watch");
      });

      test("deep link to watch", async ({ page }) => {
        await page.goto("/live?mode=watch");
        await expectFilled(page, "deep link");
      });
    });
  }
