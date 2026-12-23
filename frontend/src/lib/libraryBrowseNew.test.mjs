import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  activeLibraryFilterCount,
  buildLibraryBrowseParams,
  decadeOptions,
  libraryCountLabel,
  libraryEmptyLabel,
  libraryProgressFraction,
  libraryQueryFilters,
  parseLibraryBrowse,
} from "./libraryBrowseNew.ts";

describe("library browse (new look) URL state", () => {
  it("defaults are empty and left out of the URL", () => {
    const state = parseLibraryBrowse(new URLSearchParams(""));
    assert.deepEqual(state, {
      type: "", watch: "", genre: "", decade: "", language: "", sort: "added", table: false,
    });
    assert.equal(buildLibraryBrowseParams(new URLSearchParams(""), state).toString(), "");
  });

  it("round-trips filters and keeps other params such as tab", () => {
    const params = new URLSearchParams("tab=browse&type=movie&genre=Noir&sort=title&watch=in_progress&decade=1950&language=fr");
    const state = parseLibraryBrowse(params);
    assert.equal(state.type, "movie");
    assert.equal(state.genre, "Noir");
    assert.equal(state.sort, "title");
    const out = buildLibraryBrowseParams(params, state);
    assert.equal(out.get("tab"), "browse");
    assert.equal(parseLibraryBrowse(out).decade, "1950");
    assert.equal(out.get("sort"), "title");
  });

  it("ignores junk values", () => {
    const state = parseLibraryBrowse(new URLSearchParams("type=anime&watch=maybe&sort=zzz&decade=abc"));
    assert.equal(state.type, "");
    assert.equal(state.watch, "");
    assert.equal(state.sort, "added");
    assert.equal(state.decade, "");
  });

  it("maps to reader filters", () => {
    const filters = libraryQueryFilters(
      parseLibraryBrowse(new URLSearchParams("type=tv&watch=watched&genre=Noir&decade=1950&language=fr")),
      { offset: 48 },
    );
    assert.equal(filters.media_type, "show");
    assert.equal(filters.watched_only, true);
    assert.equal(filters.genres, "Noir");
    assert.equal(filters.year_from, 1950);
    assert.equal(filters.year_to, 1959);
    assert.equal(filters.original_language, "fr");
    assert.equal(filters.sort, "added_at");
    assert.equal(filters.offset, 48);
  });

  it("counts active phone filters without Type", () => {
    const state = parseLibraryBrowse(new URLSearchParams("type=movie&genre=Noir&watch=unwatched"));
    assert.equal(activeLibraryFilterCount(state), 2);
  });
});

describe("library browse labels and progress", () => {
  it("pluralises the count", () => {
    assert.equal(libraryCountLabel(312, "movie"), "312 movies");
    assert.equal(libraryCountLabel(1, "tv"), "1 show");
    assert.equal(libraryCountLabel(0, ""), "0 titles");
    assert.equal(libraryEmptyLabel("movie"), "No movies match these filters.");
  });

  it("derives progress for movies and shows", () => {
    assert.equal(libraryProgressFraction({ media_type: "movie", view_offset_ms: 30 * 60_000, runtime_minutes: 120 }), 0.25);
    assert.equal(libraryProgressFraction({ media_type: "movie", view_count: 1, view_offset_ms: 5 }), null);
    assert.equal(libraryProgressFraction({ media_type: "show", total_episode_count: 10, unwatched_episode_count: 6 }), 0.4);
    assert.equal(libraryProgressFraction({ media_type: "show", total_episode_count: 10, unwatched_episode_count: 0 }), null);
    assert.equal(libraryProgressFraction({ media_type: "show", total_episode_count: 10, unwatched_episode_count: 10 }), null);
  });

  it("lists decades newest first", () => {
    assert.deepEqual(decadeOptions([{ decade_start: 1950 }, { decade_start: 1970 }, { decade_start: 1950 }]), ["1970", "1950"]);
  });
});

import { DEFAULT_LIBRARY_TAB_NEW, LIBRARY_TABS_NEW, parseLibraryTabNew } from "./libraryTabs.ts";

describe("library tabs (new look)", () => {
  it("opens on Browse and keeps old tab links working", () => {
    assert.equal(DEFAULT_LIBRARY_TAB_NEW, "browse");
    assert.deepEqual(LIBRARY_TABS_NEW.map((tab) => tab.label), ["Browse", "My list", "Shelves", "Collections", "Saved"]);
    assert.equal(parseLibraryTabNew(new URLSearchParams("")), "browse");
    assert.equal(parseLibraryTabNew(new URLSearchParams("tab=watchlist")), "watchlist");
    assert.equal(parseLibraryTabNew(new URLSearchParams("tab=shelves")), "shelves");
    assert.equal(parseLibraryTabNew(new URLSearchParams("tab=saved")), "saved");
    assert.equal(parseLibraryTabNew(new URLSearchParams("tab=nope")), "browse");
  });
});
