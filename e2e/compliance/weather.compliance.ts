import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page, type Route } from "@playwright/test";
import {
  mockCuratorApis,
  mockFeatures,
  mockLiveChannelsHousehold,
  resetMockCertifications,
} from "../fixtures/api-mocks";

/**
 * Weather Channel against design/boards/weather (program repo). Board sample data, the
 * boards' clock (3:42 PM, 20 November), reduced motion so the radar and chyron hold still.
 * Each variant writes <name>.png and <name>.boxes.json for ops/compliance/run.mjs.
 */
const OUT = process.env.COMPLIANCE_OUT_DIR;
const FIXTURE = JSON.parse(
  fs.readFileSync(path.join(__dirname, "fixtures", "weather-board.json"), "utf8"),
);

type Variant = {
  name: string;
  width: number;
  height: number;
  board?: string;
  scrollTo?: string;
  fullPage?: boolean;
  boxes: Record<string, string>;
};

const STAGE_HEAD = {
  bug: "[data-testid=weather-bug]",
  upnext: ".wx-upnext",
};

const VARIANTS: Variant[] = [
  {
    name: "tv-now",
    width: 1920,
    height: 1080,
    board: "current",
    boxes: {
      ...STAGE_HEAD,
      now: "section[aria-label='Current conditions']",
      instruments: "section[aria-label='Instruments']",
      daylight: "section[aria-label='Daylight']",
    },
  },
  {
    name: "tv-hourly",
    width: 1920,
    height: 1080,
    board: "hourly",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='Next 12 hours']", chart: "[data-testid=weather-temp-curve]" },
  },
  {
    name: "tv-five-day",
    width: 1920,
    height: 1080,
    board: "five_day",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='5-day outlook']" },
  },
  {
    name: "tv-almanac",
    width: 1920,
    height: 1080,
    board: "almanac",
    boxes: {
      ...STAGE_HEAD,
      almanac: "section[aria-label='Almanac']",
      moon: "section[aria-label='Moon']",
      records: "section[aria-label='On this date']",
    },
  },
  {
    name: "tv-headlines",
    width: 1920,
    height: 1080,
    board: "headlines",
    boxes: {
      ...STAGE_HEAD,
      headlines: "section[aria-label='Headlines']",
      local: "section[aria-label='[Your town] headlines'], ol[aria-label='[Your town] headlines']",
      world: "section[aria-label='World headlines'], ol[aria-label='World headlines']",
    },
  },
  {
    name: "tv-radar",
    width: 1920,
    height: 1080,
    board: "radar",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='Radar']" },
  },
  {
    name: "tv-overview",
    width: 1920,
    height: 1080,
    board: "overview",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='The day ahead']" },
  },
  {
    name: "tv-alerts",
    width: 1920,
    height: 1080,
    board: "alerts",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='Weather alerts']" },
  },
  {
    name: "tv-regional",
    width: 1920,
    height: 1080,
    board: "regional",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='Around the region']" },
  },
  {
    name: "tv-satellite",
    width: 1920,
    height: 1080,
    board: "satellite",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='From space']" },
  },
  {
    name: "tv-webcams",
    width: 1920,
    height: 1080,
    board: "webcams",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='Look outside']" },
  },
  {
    name: "tv-seasonal",
    width: 1920,
    height: 1080,
    board: "seasonal",
    boxes: { ...STAGE_HEAD, title: "section[aria-label='The season']" },
  },
  {
    name: "ipad-now",
    width: 1194,
    height: 834,
    board: "current",
    boxes: {
      ...STAGE_HEAD,
      now: "section[aria-label='Current conditions']",
      instruments: "section[aria-label='Instruments']",
      daylight: "section[aria-label='Daylight']",
    },
  },
  {
    name: "ipad-headlines",
    width: 1194,
    height: 834,
    board: "headlines",
    boxes: {
      ...STAGE_HEAD,
      headlines: "section[aria-label='Headlines']",
      local: "section[aria-label='[Your town] headlines'], ol[aria-label='[Your town] headlines']",
    },
  },
  {
    name: "phone-top",
    width: 390,
    height: 844,
    boxes: {
      now: "section[aria-label='Right now']",
      hourly: "section[aria-label='Next 12 hours']",
      chips: "nav[aria-label='Weather sections']",
    },
  },
  {
    name: "phone-scrolled",
    width: 390,
    height: 844,
    scrollTo: "#weather-five-day",
    boxes: {
      fiveDay: "section[aria-label='5-day outlook']",
      headlines: "section[aria-label='Headlines']",
      tabs: "[role=tablist][aria-label='Headline scope']",
    },
  },
];

/** Alerts only on the alerts board, so the bulletin doesn't cover the other boards' chyron. */
function payloadFor(board: string | undefined) {
  if (board === "alerts") return FIXTURE;
  const copy = JSON.parse(JSON.stringify(FIXTURE));
  copy.boards.alerts.items = [];
  copy.segments = copy.segments.filter((s: { id: string }) => s.id !== "alerts");
  return copy;
}

async function mockAll(page: Page, board?: string) {
  resetMockCertifications();
  await mockCuratorApis(page);
  await mockFeatures(page, { live_channels_enabled: true, live_channels_ready: true });
  await mockLiveChannelsHousehold(page, { enabled: true, ready: true });
  await page.route("**/api/live/weather**", async (route: Route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(payloadFor(board)) });
  });
}

async function showBoard(page: Page, id: string) {
  const channel = page.getByTestId("weather-channel");
  const dots = page.getByTestId("weather-segment-dots").locator(".wx-dot");
  const label = (FIXTURE.segments as { id: string; label: string }[]).find((s) => s.id === id)?.label;
  if ((await channel.getAttribute("data-board")) !== id) {
    await dots.and(page.getByRole("button", { name: label, exact: true })).click();
  }
  await expect(channel).toHaveAttribute("data-board", id);
}

test.use({ timezoneId: "America/New_York", locale: "en-US", reducedMotion: "reduce" });

for (const v of VARIANTS) {
  test(v.name, async ({ page }) => {
    test.skip(!OUT, "Set COMPLIANCE_OUT_DIR to capture.");
    await page.setViewportSize({ width: v.width, height: v.height });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.clock.setFixedTime(new Date("2026-11-20T15:42:00"));
    await mockAll(page, v.board);
    await page.goto("/live?mode=weather");
    await expect(page.getByTestId("weather-channel")).toBeVisible({ timeout: 15_000 });
    if (v.board) await showBoard(page, v.board);
    if (v.scrollTo) {
      await page.locator(v.scrollTo).evaluate((node) => node.scrollIntoView({ block: "start" }));
    }
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    // Pointer away from the stage so the controls stay hidden, as on the board.
    await page.mouse.move(0, 0);
    await page.evaluate(() => document.querySelector("[data-chrome]")?.setAttribute("data-chrome", "off"));
    await page.waitForTimeout(150);
    const boxes: Record<string, unknown> = {};
    for (const [key, sel] of Object.entries(v.boxes)) {
      const loc = page.locator(sel).first();
      boxes[key] = (await loc.count()) && (await loc.isVisible()) ? await loc.boundingBox() : null;
    }
    fs.mkdirSync(OUT!, { recursive: true });
    await page.screenshot({ path: path.join(OUT!, `${v.name}.png`), fullPage: Boolean(v.fullPage), animations: "disabled", caret: "hide" });
    fs.writeFileSync(path.join(OUT!, `${v.name}.boxes.json`), JSON.stringify(boxes, null, 1));
  });
}
