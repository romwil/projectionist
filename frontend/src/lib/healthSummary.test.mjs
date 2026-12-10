import assert from "node:assert/strict";
import test from "node:test";
import {
  antennaHealthLine,
  arrivalsHealthLine,
  formatArrivalsSourceName,
  formatBytes,
  formatProblemTime,
  formatRelativeMinutes,
  formatUptime,
  playingSentence,
  problemLevelLabel,
} from "./healthSummary.ts";

test("uptime reads in the largest whole unit", () => {
  assert.equal(formatUptime(3 * 86400 + 5), "up 3 days");
  assert.equal(formatUptime(86400), "up 1 day");
  assert.equal(formatUptime(7200), "up 2 hours");
  assert.equal(formatUptime(30), "up 1 min");
});

test("bytes use decimal units like the disk tools", () => {
  assert.equal(formatBytes(1.9e12), "1.9 TB");
  assert.equal(formatBytes(214e6), "214 MB");
  assert.equal(formatBytes(0), "0 B");
});

test("playing sentence names each path and an unreachable Plex", () => {
  assert.equal(playingSentence({ total: 2, engine: 1, plex: 1 }), "1 through Projectionist · 1 on Plex");
  assert.equal(playingSentence({ total: 0, engine: 0, plex: 0 }), "Nothing playing");
  assert.equal(playingSentence({ total: 0, engine: 0, plex: null }), "Plex not reachable");
});

test("problem times: clock today, Yesterday before", () => {
  const now = new Date(2026, 11, 4, 9, 0, 0);
  assert.equal(formatProblemTime(new Date(2026, 11, 4, 3, 0, 14).getTime() / 1000, now), "03:00:14");
  assert.equal(formatProblemTime(new Date(2026, 11, 3, 21, 12, 0).getTime() / 1000, now), "Yesterday 21:12");
  assert.equal(problemLevelLabel("WARNING"), "WARN");
  assert.equal(problemLevelLabel("CRITICAL"), "ERROR");
});

test("arrivals health line formats relative time and friendly source names", () => {
  const now = 1_765_000_000;
  assert.equal(formatArrivalsSourceName("plex-events"), "the event stream");
  assert.equal(formatArrivalsSourceName("plex-poll"), "Plex poll");
  assert.equal(formatArrivalsSourceName("plex-webhook"), "Plex webhook");
  assert.equal(formatArrivalsSourceName("sonarr"), "Sonarr");
  assert.equal(formatRelativeMinutes(now - 30, now), "just now");
  assert.equal(formatRelativeMinutes(now - 12 * 60, now), "12 min ago");
  assert.equal(formatRelativeMinutes(now - 2 * 3600, now), "2 hours ago");
  assert.equal(formatRelativeMinutes(null, now), "never");
  assert.equal(
    arrivalsHealthLine(
      {
        last_seen_at: now - 120,
        last_source: "plex-events",
        poll_interval_minutes: 15,
        status: "healthy",
        stale: false,
        sources: {},
      },
      now,
    ),
    "Arrivals: last seen 2 min ago via the event stream",
  );
  assert.equal(
    arrivalsHealthLine(
      {
        last_seen_at: null,
        last_source: null,
        poll_interval_minutes: 15,
        status: "idle",
        stale: false,
        sources: {},
      },
      now,
    ),
    "Arrivals: none seen yet",
  );
});

test("antenna line: tuners online, guide depth, last error", () => {
  const until = Date.UTC(2026, 11, 23, 12) / 1000;
  assert.equal(antennaHealthLine(null), "");
  assert.equal(antennaHealthLine({ tuners: 1, online: 1, guide_until: until }, "en-US"), "Antenna: tuner online · guide through Dec 23");
  assert.equal(
    antennaHealthLine({ tuners: 2, online: 1, guide_until: null, last_error: "The tuner didn't answer." }, "en-US"),
    "Antenna: 1 of 2 tuners online · no guide yet · The tuner didn't answer.",
  );
});
