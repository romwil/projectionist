import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatEpisodeAirDate,
  formatFullEpisodeAirDate,
  formatSeasonAirYears,
  normalizeIsoDate,
} from "./airDates.ts";
import { normalizeShowSeasonsPayload } from "./showSeasons.ts";

describe("airDates helpers", () => {
  it("normalizes valid ISO dates and rejects malformed or impossible values", () => {
    assert.equal(normalizeIsoDate("2015-05-05"), "2015-05-05");
    assert.equal(normalizeIsoDate("2015-05-05T18:30:00Z"), "2015-05-05");
    assert.equal(normalizeIsoDate(""), null);
    assert.equal(normalizeIsoDate(null), null);
    assert.equal(normalizeIsoDate(undefined), null);
    assert.equal(normalizeIsoDate("not-a-date"), null);
    assert.equal(normalizeIsoDate("2015-02-30"), null);
    assert.equal(normalizeIsoDate("2015-13-01"), null);
  });

  it("formats past and future episode row air dates without Invalid Date", () => {
    const past = formatEpisodeAirDate("2015-05-05", { todayIso: "2026-12-06" });
    assert.deepEqual(past, {
      text: "5 May 2015",
      isFuture: false,
      iso: "2015-05-05",
    });

    const futureSameYear = formatEpisodeAirDate("2026-12-12", { todayIso: "2026-12-06" });
    assert.deepEqual(futureSameYear, {
      text: "Airs 12 Dec",
      isFuture: true,
      iso: "2026-12-12",
    });

    const futureNextYear = formatEpisodeAirDate("2027-01-14", { todayIso: "2026-12-06" });
    assert.deepEqual(futureNextYear, {
      text: "Airs 14 Jan 2027",
      isFuture: true,
      iso: "2027-01-14",
    });

    assert.equal(formatEpisodeAirDate(null, { todayIso: "2026-12-06" }), null);
    assert.equal(formatEpisodeAirDate("invalid", { todayIso: "2026-12-06" }), null);
  });

  it("formats full episode header air dates for past, future, and missing values", () => {
    const past = formatFullEpisodeAirDate("2010-05-18", { todayIso: "2026-12-06" });
    assert.deepEqual(past, {
      text: "Aired Tuesday, 18 May 2010",
      isFuture: false,
      iso: "2010-05-18",
    });

    const future = formatFullEpisodeAirDate("2026-12-10", { todayIso: "2026-12-06" });
    assert.deepEqual(future, {
      text: "Airs Thursday 10 Dec",
      isFuture: true,
      iso: "2026-12-10",
    });

    assert.equal(formatFullEpisodeAirDate("", { todayIso: "2026-12-06" }), null);
    assert.equal(formatFullEpisodeAirDate("2026-02-31", { todayIso: "2026-12-06" }), null);
  });

  it("formats season chip year or year span cleanly", () => {
    assert.equal(formatSeasonAirYears("2015-01-04", "2015-03-22"), "2015");
    assert.equal(formatSeasonAirYears("2015-09-20", "2016-05-15"), "2015–2016");
    assert.equal(formatSeasonAirYears("2015-09-20", null), "2015");
    assert.equal(formatSeasonAirYears(null, "2016-05-15"), "2016");
    assert.equal(formatSeasonAirYears(null, null), "");
    assert.equal(formatSeasonAirYears("bad", "also-bad"), "");
  });

  it("preserves and derives season and episode air dates in normalizeShowSeasonsPayload", () => {
    const normalized = normalizeShowSeasonsPayload({
      show_id: 1,
      show_title: "Harbor Lights",
      seasons: [
        {
          season_number: 1,
          episode_count: 2,
          watched_count: 1,
          episodes: [
            {
              rating_key: "ep-1",
              season_number: 1,
              episode_number: 1,
              title: "One",
              aired_at: "2015-10-01",
            },
            {
              rating_key: "ep-2",
              season_number: 1,
              episode_number: 2,
              title: "Two",
              air_date: "2016-02-02",
            },
          ],
        },
        {
          season_number: 2,
          episode_count: 1,
          watched_count: 0,
          episodes: [
            {
              rating_key: "ep-3",
              season_number: 2,
              episode_number: 1,
              title: "Three",
              air_date: "not-a-date",
            },
          ],
        },
      ],
    });
    assert.equal(normalized.seasons[0].air_date_first, "2015-10-01");
    assert.equal(normalized.seasons[0].air_date_last, "2016-02-02");
    assert.equal(normalized.seasons[0].episodes[0].air_date, "2015-10-01");
    assert.equal(normalized.seasons[1].air_date_first, null);
    assert.equal(normalized.seasons[1].air_date_last, null);
    assert.equal(normalized.seasons[1].episodes[0].air_date, null);
  });
});
