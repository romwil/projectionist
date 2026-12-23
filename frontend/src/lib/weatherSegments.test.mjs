import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  alertKind,
  alertsHeadline,
  alertSummary,
  dayParts,
  daylightBars,
  daylightMinutes,
  daylightStory,
  nextSolstice,
  regionalChips,
  regionalFacts,
  skyIcon,
  webcamAge,
} from "./weatherStage.ts";

const hour = (h, temp, extra = {}) => ({
  time: `2026-12-08T${String(h % 24).padStart(2, "0")}:00`.replace(
    "12-08T0",
    h >= 24 ? "12-09T0" : "12-08T0",
  ),
  temp,
  code: 1,
  sky: "Mostly sunny",
  precip: 0,
  ...extra,
});

describe("weather segment boards", () => {
  it("maps WMO codes to the board's sky pictures", () => {
    assert.equal(skyIcon(0), "sun");
    assert.equal(skyIcon(2), "partly");
    assert.equal(skyIcon(3), "cloud");
    assert.equal(skyIcon(61), "rain");
    assert.equal(skyIcon(73), "snow");
    assert.equal(skyIcon(0, true), "moon");
  });

  it("splits the next 12 hours into Morning / Afternoon / Tonight", () => {
    const hours = [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19].map((h, i) =>
      hour(h, 40 + i, h === 15 ? { precip: 30 } : {}),
    );
    const parts = dayParts(hours);
    assert.deepEqual(
      parts.map((p) => p.name),
      ["Morning", "Afternoon", "Tonight"],
    );
    assert.equal(parts[0].temp, 43, "morning shows its warmest hour");
    assert.equal(parts[1].precip, 30);
    assert.equal(parts[2].temp, 50, "tonight shows its coolest hour");
    assert.equal(parts[2].icon, "moon");
  });

  it("fills the third card with tomorrow when the hours cover two parts", () => {
    const hours = [16, 17, 18, 19, 20, 21, 22, 23].map((h) => hour(h, 50));
    const parts = dayParts(hours, [
      {},
      { date: "2026-12-09", high: 55, sky: "Rain", precip: 70, code: 61 },
    ]);
    assert.deepEqual(
      parts.map((p) => p.name),
      ["Afternoon", "Tonight", "Tomorrow"],
    );
    assert.equal(parts[2].icon, "rain");
  });

  it("counts alerts by kind for the headline", () => {
    const items = [
      { event: "Winter Storm Warning", is_warning: true },
      { event: "Wind Advisory" },
      { event: "Frost Advisory" },
    ];
    assert.equal(alertKind(items[1]), "advisory");
    assert.equal(alertsHeadline(items), "One warning and two advisories for your area.");
    assert.equal(
      alertsHeadline([{ event: "Special Weather Statement" }]),
      "One statement for your area.",
    );
    assert.equal(alertsHeadline([]), "");
  });

  it("summarises an alert in two sentences", () => {
    const text =
      "* WHAT...Heavy snow, 6 to 10 inches. Travel will be very difficult. Gusts to 40 mph.\n\n* WHERE...[Your county].";
    assert.equal(
      alertSummary({ description: text }),
      "Heavy snow, 6 to 10 inches. Travel will be very difficult.",
    );
    assert.equal(
      alertSummary({ headline: "Icy spots on untreated roads." }, 1),
      "Icy spots on untreated roads.",
    );
  });

  it("places regional chips around home without overlaps", () => {
    const cities = [
      { name: "N", latitude: 41, longitude: -88, temp: 54, code: 3 },
      { name: "E", latitude: 40, longitude: -87, temp: 51, code: 61 },
      { name: "S", latitude: 39.2, longitude: -88.1, temp: 60, code: 0 },
      { name: "W", latitude: 40.05, longitude: -88.9, temp: 56, code: 0 },
    ];
    const chips = regionalChips(cities, {
      latitude: 40,
      longitude: -88,
      name: "Home",
      temp: 58,
      code: 0,
    });
    assert.equal(chips.length, 5);
    assert.ok(chips[0].home);
    const n = chips.find((c) => c.name === "N");
    const s = chips.find((c) => c.name === "S");
    assert.ok(n.y < chips[0].y && s.y > chips[0].y, "north is up, south is down");
    for (let i = 0; i < chips.length; i++)
      for (let j = i + 1; j < chips.length; j++)
        assert.ok(
          Math.abs(chips[i].x - chips[j].x) >= 250 || Math.abs(chips[i].y - chips[j].y) >= 58,
          `${chips[i].name} and ${chips[j].name} overlap`,
        );
    const facts = regionalFacts(chips);
    assert.equal(facts.warmest, "S 60°");
    assert.equal(facts.coldest, "E 51°");
    assert.equal(facts.wettest, "E · rain");
  });

  it("labels a webcam still by its age", () => {
    const now = new Date("2026-12-08T15:42:00");
    assert.equal(webcamAge("2026-12-08T15:40:00", now).label, "LIVE · 2 min ago");
    assert.equal(webcamAge("2026-12-08T13:05:00", now).live, false);
  });

  it("computes daylight and the season's turn", () => {
    const today = new Date(2026, 11, 8);
    const minutes = daylightMinutes(41.9, today);
    assert.ok(
      minutes > 9 * 60 && minutes < 9.5 * 60,
      `about 9 h 15 min at 42°N in December (got ${minutes})`,
    );
    assert.equal(nextSolstice(today).getMonth(), 11);
    const bars = daylightBars(41.9, today);
    assert.equal(bars.length, 12);
    assert.equal(bars.filter((b) => b.turn).length, 1);
    assert.equal(bars[11].turn, true, "the solstice week is the accent bar");
    assert.equal(Math.max(...bars.map((b) => b.height)), 389);
    assert.equal(daylightStory(41.9, today).headline, "The days stop shrinking in two weeks.");
    assert.match(
      daylightStory(41.9, today).note,
      /^The shortest day is Dec 21\. From then, about \w+ minutes? more each day\.$/,
    );
  });
});
