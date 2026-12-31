import test from "node:test";
import assert from "node:assert/strict";
import {
  extractAboutChips,
  extractCastMembers,
  formatFileSize,
  formatLibraryLine,
  formatRemainingDuration,
  formatResumeButtonLabel,
  formatRuntimeMinutes,
  formatTmdbScore,
  contrastInkForHex,
  normalizeCurator,
  normalizeTvStatus,
  resolveShowPrimaryResume,
  runtimeMinutesFromMs,
  selectInitialSeasonNumber,
  splitReasonHighlight,
} from "./titleDetailNew.ts";

test("formatRemainingDuration formats hours and minutes cleanly", () => {
  assert.equal(formatRemainingDuration(3_734_000), "1:02:14 left");
  assert.equal(formatRemainingDuration(1_080_000), "18 min left");
  assert.equal(formatRemainingDuration(0), "");
});

test("formatResumeButtonLabel formats movie and TV labels", () => {
  assert.equal(
    formatResumeButtonLabel({ offset_ms: 1_800_000, remaining_ms: 3_734_000 }, "movie"),
    "Resume · 1:02:14 left",
  );
  assert.equal(
    formatResumeButtonLabel(
      { season_number: 2, episode_number: 5, offset_ms: 600_000, remaining_ms: 1_080_000 },
      "show",
    ),
    "Resume S2 E5 · 18 min left",
  );
  assert.equal(
    formatResumeButtonLabel({ season_number: 2, episode_number: 6, offset_ms: 0 }, "show"),
    "Play S2 E6",
  );
});

test("splitReasonHighlight highlights the seed title case-insensitively", () => {
  const segs = splitReasonHighlight(
    "You watched Harbor Watch; Signal Tower — Elena Vance is behind both.",
    "Harbor Watch",
  );
  assert.deepEqual(segs, [
    { text: "You watched ", isSeed: false },
    { text: "Harbor Watch", isSeed: true },
    { text: "; Signal Tower — Elena Vance is behind both.", isSeed: false },
  ]);
  assert.deepEqual(splitReasonHighlight("A quiet thriller.", ""), [
    { text: "A quiet thriller.", isSeed: false },
  ]);
});

test("normalizeCurator falls back to the accent token and initial", () => {
  assert.deepEqual(normalizeCurator({ name: "Clara", accent: "#d97706", initial: "C" }), {
    name: "Clara",
    accent: "#d97706",
    initial: "C",
  });
  assert.deepEqual(normalizeCurator({ name: "Milo", accent: "javascript:bad" }), {
    name: "Milo",
    accent: "var(--accent)",
    initial: "M",
  });
});

test("formatLibraryLine shows badges only when playability provides them", () => {
  assert.equal(
    formatLibraryLine({ is_4k: true, is_hdr: true, hdr: "HDR10" }, 14_200_000_000),
    "4K · HDR10 · 14.2 GB",
  );
  assert.equal(formatLibraryLine(null, 8_400_000_000), "8.40 GB");
  assert.equal(formatLibraryLine(null, 0), "");
  assert.equal(
    formatLibraryLine(
      { is_4k: true, audio: "DTS 5.1", subtitles: "English", how: "direct" },
      0,
    ),
    "4K · DTS 5.1 · English · direct",
  );
});

test("extractCastMembers caps at 7 and dedupes", () => {
  const cast = extractCastMembers(
    {
      credits: [
        { name: "Samira Cole", department: "Acting", character: "Mara", tmdb_person_id: 11 },
        { name: "Elena Vance", department: "Directing", job: "Director", tmdb_person_id: 12 },
        { name: "David Park", department: "Acting", character: "Toby", tmdb_person_id: 13 },
      ],
      cast: ["Samira Cole", "Nadia Lin"],
    },
    7,
  );
  assert.equal(cast.length, 3);
  assert.equal(cast[0].character, "Mara");
  assert.equal(cast[0].initials, "SC");
  assert.equal(cast[2].name, "Nadia Lin");
});

test("extractAboutChips separates motifs/themes from keywords without duplicates", () => {
  const chips = extractAboutChips({
    plot_knowledge: { motifs: ["Lighthouse"], themes: ["Isolation"] },
    keywords: ["lighthouse", "harbor", "storm"],
  });
  assert.deepEqual(chips.concepts, ["Lighthouse", "Isolation"]);
  assert.deepEqual(chips.keywords, ["harbor", "storm"]);
});

test("selectInitialSeasonNumber prefers resume season then season 1", () => {
  const seasons = [{ season_number: 0 }, { season_number: 1 }, { season_number: 2 }];
  assert.equal(selectInitialSeasonNumber(seasons, { season_number: 2 }), 2);
  assert.equal(selectInitialSeasonNumber(seasons, null), 1);
});

test("formatters handle runtime, file size, TMDB score, TV status", () => {
  assert.equal(formatRuntimeMinutes(134), "2h 14m");
  assert.equal(formatRuntimeMinutes(52), "52 min");
  assert.equal(formatFileSize(850_000_000), "850 MB");
  assert.equal(formatTmdbScore(8.14), "TMDB 8.1");
  assert.equal(normalizeTvStatus("Returning Series"), "Returning");
  assert.equal(normalizeTvStatus("Ended"), "Ended");
  assert.equal(normalizeTvStatus("Released"), "");
});

test("contrastInkForHex answers with tokens, never literals", () => {
  assert.equal(contrastInkForHex("var(--accent)"), "var(--accent-text)");
  assert.equal(contrastInkForHex("#f5d77a"), "var(--accent-text)");
  assert.equal(contrastInkForHex("#1e3a5f"), "var(--ink-on-media)");
});

test("runtimeMinutesFromMs rounds half-up consistently with player duration", () => {
  assert.equal(runtimeMinutesFromMs(2_675_000), 45);
  assert.equal(runtimeMinutesFromMs(2_670_000), 45);
  assert.equal(runtimeMinutesFromMs(2_669_999), 44);
  assert.equal(runtimeMinutesFromMs(15_000), 1);
  assert.equal(runtimeMinutesFromMs(null, 44), 44);
  assert.equal(formatRuntimeMinutes(44, 2_675_000), "45 min");
});

test("resolveShowPrimaryResume picks next unwatched episode when show has progress", () => {
  const seasons = [
    {
      season_number: 0,
      episodes: [
        {
          rating_key: "ep-s0e1",
          season_number: 0,
          episode_number: 1,
          title: "Special",
          unwatched: true,
        },
      ],
    },
    {
      season_number: 1,
      episodes: [
        {
          rating_key: "ep-s1e1",
          season_number: 1,
          episode_number: 1,
          title: "Pilot",
          unwatched: false,
        },
      ],
    },
    {
      season_number: 5,
      episodes: [
        {
          rating_key: "ep-s5e1",
          season_number: 5,
          episode_number: 1,
          title: "Premiere",
          unwatched: false,
        },
        {
          rating_key: "ep-s5e2",
          season_number: 5,
          episode_number: 2,
          title: "Next Up",
          unwatched: true,
          duration_ms: 2_675_000,
        },
      ],
    },
  ];

  const resolved = resolveShowPrimaryResume(null, seasons);
  assert.equal(resolved?.season_number, 5);
  assert.equal(resolved?.episode_number, 2);
  assert.equal(resolved?.plex_rating_key, "ep-s5e2");
  assert.equal(formatResumeButtonLabel(resolved, "show"), "Play S5 E2");

  // Stale watched S1 E1 resume must advance to S5 E2
  const fromStale = resolveShowPrimaryResume(
    { plex_rating_key: "ep-s1e1", season_number: 1, episode_number: 1, offset_ms: 0 },
    seasons,
  );
  assert.equal(fromStale?.season_number, 5);
  assert.equal(fromStale?.episode_number, 2);

  // Active in-progress offset always wins
  const active = {
    plex_rating_key: "ep-s5e2",
    season_number: 5,
    episode_number: 2,
    offset_ms: 600_000,
    remaining_ms: 2_075_000,
  };
  assert.deepEqual(resolveShowPrimaryResume(active, seasons), active);
  assert.equal(formatResumeButtonLabel(active, "show"), "Resume S5 E2 · 35 min left");

  // Active in-progress episode in seasons wins when detail.resume is null
  const seasonsWithOffset = [
    {
      season_number: 5,
      episodes: [
        {
          rating_key: "ep-s5e2",
          season_number: 5,
          episode_number: 2,
          title: "Next Up",
          unwatched: true,
          offset_ms: 600_000,
          duration_ms: 2_675_000,
        },
      ],
    },
  ];
  const fromOffset = resolveShowPrimaryResume(null, seasonsWithOffset);
  assert.equal(fromOffset?.season_number, 5);
  assert.equal(fromOffset?.episode_number, 2);
  assert.equal(formatResumeButtonLabel(fromOffset, "show"), "Resume S5 E2 · 35 min left");
  assert.equal(
    formatResumeButtonLabel(
      { plex_rating_key: "ep-s5e2", season_number: 5, episode_number: 2, offset_ms: 300_000 },
      "show",
    ),
    "Resume S5 E2",
  );

  // Fully watched show returns null ("Play"), never a stale watched episode
  const allWatchedSeasons = [
    {
      season_number: 1,
      episodes: [
        {
          rating_key: "ep-1",
          season_number: 1,
          episode_number: 1,
          title: "Pilot",
          unwatched: false,
        },
      ],
    },
  ];
  assert.equal(
    resolveShowPrimaryResume(
      { plex_rating_key: "ep-1", season_number: 1, episode_number: 1, offset_ms: 0 },
      allWatchedSeasons,
    ),
    null,
  );

  // Untouched show with no progress stays null ("Play")
  const unwatchedSeasons = [
    {
      season_number: 1,
      episodes: [
        {
          rating_key: "ep-1",
          season_number: 1,
          episode_number: 1,
          title: "Pilot",
          unwatched: true,
        },
      ],
    },
  ];
  assert.equal(resolveShowPrimaryResume(null, unwatchedSeasons), null);
});
