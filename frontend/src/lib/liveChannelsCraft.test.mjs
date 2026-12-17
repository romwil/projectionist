import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  collectionPublishButtonLabel,
  groupLiveCollections,
  liveCollectionOptionLabel,
  stationIdentityPatch,
  craftDraftFromStation,
  filterLiveCollections,
  findLiveCollection,
} from "./liveChannelsCraft.ts";

describe("liveChannelsCraft", () => {
  const collections = [
    { id: "plex:1", title: "Action Pack", label: "Action Pack", source: "plex", media_type: "movie" },
    { id: "pub:2", title: "Kids Hour", label: "Kids Hour", source: "published", media_type: "show" },
    { id: "plex:3", title: "101 Dalmatians", label: "101 Dalmatians", source: "plex", media_type: "movie" },
  ];

  it("filters collections by media scope and search query", () => {
    const tvOnly = filterLiveCollections(collections, { mediaScope: "tv" });
    assert.equal(tvOnly.length, 1);
    assert.equal(tvOnly[0].id, "pub:2");

    const searched = filterLiveCollections(collections, {
      mediaScope: "both",
      filterQuery: "dalmatians",
    });
    assert.equal(searched.length, 1);
    assert.equal(searched[0].title, "101 Dalmatians");
  });

  it("keeps a selected collection visible when filtered out", () => {
    const rows = filterLiveCollections(collections, {
      mediaScope: "tv",
      filterQuery: "action",
      selectedId: "plex:1",
    });
    assert.equal(rows.length, 1);
    assert.equal(rows[0].id, "plex:1");
  });

  it("finds a collection by id", () => {
    assert.equal(findLiveCollection(collections, "pub:2")?.title, "Kids Hour");
    assert.equal(findLiveCollection(collections, ""), null);
  });

  it("builds publish button labels from the selected collection", () => {
    assert.equal(
      collectionPublishButtonLabel({ selected: collections[2] }),
      "Publish “101 Dalmatians”",
    );
    assert.equal(
      collectionPublishButtonLabel({ selected: null, emptyLabel: "Select a collection to publish" }),
      "Select a collection to publish",
    );
    assert.equal(
      collectionPublishButtonLabel({ selected: collections[0], busy: true }),
      "Publishing…",
    );
  });

  it("seeds station Settings draft with the Tunarr channel name", () => {
    const draft = craftDraftFromStation({
      name: "Mystery",
      media_scope: "movies",
      craft_filters: { genres: ["Thriller"], decade: 1970 },
    });
    assert.equal(draft.name, "Mystery");
    assert.equal(draft.media_scope, "movies");
    assert.deepEqual(draft.genres, ["Thriller"]);
    assert.equal(draft.decade, "1970");
  });
});


it("picker groups lists in a fixed order, Plex last", () => {
  const groups = groupLiveCollections([
    { id: "p1", title: "Plex One", source: "plex", group: "plex" },
    { id: "c1", title: "Example Course", source: "list", group: "course" },
    { id: "m1", title: "Mine", source: "list", group: "mine" },
    { id: "s1", title: "From a member", source: "list", group: "shared" },
  ]);
  assert.deepEqual(groups.map((g) => g.id), ["mine", "course", "shared", "plex"]);
});

it("option labels tell same-named lists apart", () => {
  assert.equal(
    liveCollectionOptionLabel({ title: "Nights", item_count: 12, media_types: { movie: 9, show: 3 }, group: "mine" }),
    "Nights · 12 titles · 9 movies, 3 shows",
  );
  assert.equal(
    liveCollectionOptionLabel({ title: "Nights", item_count: 1, media_type: "show", group: "shared", owner_name: "Sam" }),
    "Nights · 1 title · shows · Sam",
  );
});

it("station edits send only what changed", () => {
  const saved = { number: 104, programming_mode: "sequential", collection_id: "a", youth_safe: false };
  assert.deepEqual(
    stationIdentityPatch({ number: "104", programming_mode: "sequential", collection_id: "a", youth_safe: false }, saved),
    {},
  );
  assert.deepEqual(
    stationIdentityPatch(
      { number: "120", programming_mode: "shuffle", collection_id: "b", collection_title: "B", youth_safe: true },
      saved,
    ),
    { number: 120, programming_mode: "shuffle", collection_id: "b", collection_title: "B", youth_safe: true },
  );
  assert.deepEqual(stationIdentityPatch({ number: "abc" }, saved), {});
});
