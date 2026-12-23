import { defineConfig, devices } from "@playwright/test";

// Board compliance capture (design/README.md, "Build to the boards").
// Mocked app only. Writes PNGs and key boxes to COMPLIANCE_OUT_DIR, which points at the
// private program repo (visual/<screen>/app); the images never enter this public tree.
//   COMPLIANCE_OUT_DIR=../projectionist-program/visual/weather/app npx playwright test -c playwright.compliance.config.ts weather
const port = process.env.E2E_PORT || "8799";
if (port === "8788" || port === "8790" || port === "8792") {
  throw new Error(`Refusing E2E_PORT ${port}. Compliance captures use the mocked e2e server.`);
}
const baseURL = process.env.E2E_BASE_URL || `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e/compliance",
  testMatch: /\.compliance\.ts$/,
  fullyParallel: true,
  retries: 0,
  workers: 4,
  reporter: [["list"]],
  timeout: 60_000,
  use: {
    ...devices["Desktop Chrome"],
    browserName: "chromium",
    deviceScaleFactor: 1,
    baseURL,
    trace: "off",
    screenshot: "off",
    serviceWorkers: "block",
    launchOptions: { args: ["--disable-gpu", "--force-color-profile=srgb", "--disable-lcd-text"] },
  },
  webServer: {
    command: "node scripts/start-e2e-server.mjs",
    url: `${baseURL}/api/health`,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
