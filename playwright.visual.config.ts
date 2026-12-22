import { existsSync } from "node:fs";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// Screenshot baseline for the UI redo (docs/roadmap/accepted/2026-11-30-ui-redo-foundations.md, Part 3).
// Compare: npm run test:visual. Update after an intended change: npm run test:visual:update.
// The images are maintainer-only and stored privately, outside this repo. They show the
// screens with mock data, and they are kept out of the public tree on purpose.
// VISUAL_BASELINE_DIR points at them; the default is a sibling checkout of the program repo.
const baselineDir = path.resolve(
  __dirname,
  process.env.VISUAL_BASELINE_DIR || "../projectionist-program/visual/baseline",
);
const updating = process.argv.some((arg) => arg.startsWith("--update-snapshots") || arg === "-u");
// Workers reload this config without the CLI flags; only the runner checks.
const inWorker = process.env.TEST_WORKER_INDEX !== undefined;
if (!updating && !inWorker && !existsSync(baselineDir)) {
  throw new Error(
    `No screenshot baseline at ${baselineDir}. Set VISUAL_BASELINE_DIR to the private baseline folder.`,
  );
}
// Mocked e2e port 8799. Never 8788 (often a tunnel to production), 8790 or 8792.
const port = process.env.E2E_PORT || "8799";
if (port === "8788" || port === "8790" || port === "8792") {
  throw new Error(`Refusing E2E_PORT ${port}. The visual baseline uses 8799.`);
}
const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${port}`;

// Software rendering, sRGB and greyscale text: GPU blur and LCD text vary under load.
const chromium = {
  ...devices["Desktop Chrome"],
  browserName: "chromium" as const,
  deviceScaleFactor: 1,
  launchOptions: { args: ["--disable-gpu", "--force-color-profile=srgb", "--disable-lcd-text"] },
};

export default defineConfig({
  testDir: "./e2e/visual",
  testMatch: /\.visual\.ts$/,
  snapshotPathTemplate: `${baselineDir}/{projectName}/{arg}{ext}`,
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: process.env.CI ? 2 : 4,
  reporter: [["list"]],
  timeout: 60_000,
  expect: {
    // Not one pixel may change, beyond about 2/255 per channel. Under load the rasteriser
    // rounds a rounded corner at the window edge one value differently between runs.
    toHaveScreenshot: { threshold: 0.01, maxDiffPixels: 0 },
  },
  use: {
    baseURL,
    trace: "off",
    screenshot: "off",
    serviceWorkers: "block",
  },
  projects: [
    { name: "desktop-1440", use: { ...chromium, viewport: { width: 1440, height: 900 } } },
    { name: "ipad-1194", use: { ...chromium, viewport: { width: 1194, height: 834 }, hasTouch: true } },
    {
      name: "phone-390",
      use: { ...chromium, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true },
    },
  ],
  webServer: {
    command: "node scripts/start-e2e-server.mjs",
    url: `${baseURL}/api/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
