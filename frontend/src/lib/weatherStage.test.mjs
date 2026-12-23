import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  almanacDate,
  compassDegrees,
  dayLength,
  dayLengthDelta,
  daylight,
  fiveDayColumns,
  hourlyChart,
  hourlyHeadline,
  moonShadowOffset,
  nextMoon,
  peakRainIndex,
  rangeBars,
  shortHourLabel,
  stageScale,
  sunOnArc,
  warmestIndex,
} from "./weatherStage.ts";

// The boards' sample data (design/boards/weather/tv-hourly.html, tv-five-day.html).
const HOURS = [
  ["4 PM", 58, 0],
  ["5 PM", 60, 0],
  ["6 PM", 61, 0],
  ["7 PM", 60, 5],
  ["8 PM", 57, 10],
  ["9 PM", 54, 20],
  ["10 PM", 52, 30],
  ["11 PM", 50, 40],
  ["12 AM", 49, 35],
  ["1 AM", 48, 20],
  ["2 AM", 47, 10],
  ["3 AM", 46, 5],
].map(([label, temp, precip], i) => ({
  label,
  temp,
  precip,
  time: `2026-11-${i < 8 ? "20" : "21"}T${String((16 + i) % 24).padStart(2, "0")}:00`,
}));

const DAYS = [
  { weekday: "FRI", high: 61, low: 44, precip: 10 },
  { weekday: "SAT", high: 55, low: 41, precip: 60 },
  { weekday: "SUN", high: 49, low: 38, precip: 80 },
  { weekday: "MON", high: 52, low: 35, precip: 20 },
  { weekday: "TUE", high: 63, low: 40, precip: 0 },
];

describe("weather stage", () => {
  it("scales the stage uniformly to fit (letterboxed)", () => {
    assert.equal(stageScale(1920, 1080), 1);
    assert.equal(stageScale(1440, 900), 0.75);
    assert.equal(stageScale(1920, 1200), 1);
    assert.equal(stageScale(0, 0), 1);
  });

  it("places the hourly curve and rain bars where the board draws them", () => {
    const pts = hourlyChart(HOURS);
    assert.deepEqual(
      pts.map((p) => p.x),
      [140, 289, 438, 587, 736, 885, 1035, 1184, 1333, 1482, 1631, 1780],
    );
    assert.equal(pts[2].y, 317);
    assert.equal(pts[11].y, 567);
    assert.equal(pts[0].y, 367);
    assert.equal(pts[7].barHeight, 128);
    assert.equal(pts[7].barY, 732);
    assert.equal(pts[3].label, "7P");
    assert.equal(warmestIndex(HOURS), 2);
    assert.equal(peakRainIndex(HOURS), 7);
  });

  it("writes the hourly headline from the hours", () => {
    assert.equal(hourlyHeadline(HOURS), "Warmest at 6 PM, then a cool, damp night.");
    assert.equal(hourlyHeadline(HOURS.slice(0, 3)), "Warming to 61° by 6 PM.");
    assert.equal(hourlyHeadline([]), "");
  });

  it("puts every day on one temperature scale (tv-five-day)", () => {
    const cols = fiveDayColumns(DAYS);
    assert.deepEqual(
      cols.map((c) => [c.name, c.highTop, c.barTop, c.barHeight, c.lowTop]),
      [
        ["Today", 81, 151, 153, 318],
        ["Sat", 135, 205, 126, 345],
        ["Sun", 189, 259, 99, 372],
        ["Mon", 162, 232, 153, 399],
        ["Tue", 63, 133, 207, 354],
      ],
    );
    assert.equal(cols[1].rain, "60% rain");
    assert.ok(cols[0].today && !cols[1].today);
    const bars = rangeBars(DAYS);
    assert.equal(bars[3].left, 0);
    assert.equal(bars[4].left + bars[4].width, 100);
  });

  it("reads the instruments and the sky", () => {
    assert.equal(compassDegrees("NW"), 315);
    assert.equal(compassDegrees("??"), null);
    assert.equal(shortHourLabel("12 AM"), "12A");
    assert.deepEqual(sunOnArc(0), { x: 10, y: 130 });
    assert.deepEqual(sunOnArc(1), { x: 410, y: 130 });
    assert.equal(sunOnArc(0.5).y, 40);
    const d = daylight("2026-11-20T06:52", "2026-11-20T16:41", new Date(2026, 10, 20, 15, 42));
    assert.equal(d.rise, "6:52 AM");
    assert.equal(d.set, "4:41 PM");
    assert.equal(d.note, "59 minutes of sun left");
    assert.equal(daylight("6:52 AM", "4:41 PM", new Date(2026, 10, 20, 18, 0)).note, "The sun set at 4:41 PM");
  });

  it("writes the almanac lines", () => {
    assert.equal(almanacDate("2026-11-20"), "NOVEMBER 20");
    assert.equal(dayLength(589), "9 h 49 m");
    assert.equal(dayLengthDelta(-120), "2 minutes less than yesterday");
    assert.equal(dayLengthDelta(45), "45 seconds more than yesterday");
    assert.equal(nextMoon(25.5), "New moon in 4 days");
    assert.equal(nextMoon(11.2), "Full moon in 4 days");
    assert.equal(moonShadowOffset(12, 25.5), 91);
    assert.ok(moonShadowOffset(12, 3) < 0);
  });
});
