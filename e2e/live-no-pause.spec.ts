/**
 * Live is broadcast TV: nothing a viewer does pauses it.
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

test.use({ hasTouch: true, viewport: { width: 1024, height: 768 } });

async function openLive(page: Page) {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, {
    live_channels_enabled: true,
    live_channels_ready: true,
    user: { id: "owner-1", display_name: "Owner", role: "owner" },
  });
  await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  await page.route("**/e2e-fixture/live.webm*", (route) =>
    route.fulfill({ status: 200, contentType: "video/webm", body: CLIP }),
  );
  await page.route("**/api/live-channels/tune", (route) =>
    route.fulfill({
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
    }),
  );
  await page.goto("/live?mode=watch");
  await expect.poll(() => paused(page), { timeout: 20_000 }).toBe(false);
  // Loop the short clip, so the only way it can stop is a pause.
  await page.getByTestId("live-player-video").evaluate((video) => {
    (video as HTMLVideoElement).loop = true;
  });
}

const paused = (page: Page) =>
  page
    .getByTestId("live-player-video")
    .evaluate((video) => (video as HTMLVideoElement).paused);

/** Taps reach the picture once the controls, which cover it, have faded. */
async function controlsFaded(page: Page) {
  await expect(page.getByTestId("live-player")).toHaveAttribute(
    "data-osd",
    "hidden",
    { timeout: 10_000 },
  );
}

test("touch, click, Space and K never pause a channel", async ({ page }) => {
  await openLive(page);
  const box = await page.getByTestId("live-player").boundingBox();
  const x = box!.x + box!.width / 2;
  const y = box!.y + box!.height * 0.3;
  const actions: Array<[string, () => Promise<void>]> = [
    ["touch", () => page.touchscreen.tap(x, y)],
    ["click", () => page.mouse.click(x, y)],
    ["Space", () => page.keyboard.press("Space")],
    ["K", () => page.keyboard.press("k")],
  ];
  for (const [name, act] of actions) {
    await controlsFaded(page);
    await act();
    // Past the double-tap window, when a single tap is acted on.
    await page.waitForTimeout(700);
    expect
      .soft(await paused(page), `${name} leaves the channel playing`)
      .toBe(false);
    // Start it again, so each action is judged on its own.
    await page
      .getByTestId("live-player-video")
      .evaluate((video) => (video as HTMLVideoElement).play());
  }
  await expect(page.getByTestId("live-player-tap")).toHaveCount(0);
});

test("a tap still starts a picture the system stopped", async ({ page }) => {
  await openLive(page);
  await controlsFaded(page);
  await page
    .getByTestId("live-player-video")
    .evaluate((video) => (video as HTMLVideoElement).pause());
  expect(await paused(page)).toBe(true);
  const box = await page.getByTestId("live-player").boundingBox();
  await page.touchscreen.tap(
    box!.x + box!.width / 2,
    box!.y + box!.height * 0.3,
  );
  await expect.poll(() => paused(page)).toBe(false);
});

test("a key on a hold card shows no Tap to play", async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, {
    live_channels_enabled: true,
    live_channels_ready: true,
    user: { id: "owner-1", display_name: "Owner", role: "owner" },
  });
  await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  await page.route("**/api/live-channels/tune", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        is_flex: true,
        stream_url: "",
        offset_ms: 0,
        remaining_ms: 60_000,
      }),
    }),
  );
  await page.goto("/live?mode=watch");
  const player = page.getByTestId("live-player");
  await expect(player).toBeVisible();
  await controlsFaded(page);
  await player.press("k");
  await expect(player).not.toHaveAttribute("data-osd", "hidden");
  await page.waitForTimeout(500);
  await expect(page.getByTestId("live-player-tap")).toHaveCount(0);
});
