import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  beyondHeadline,
  pickRandom,
  personCardRole,
  personDepartments,
  personFacts,
  personGridItems,
  personRoleTabs,
  personStats,
  playableUnwatched,
} from "./personPageNew.ts";

const titles = [
  { media_type: "movie", tmdb_id: 1, rating_key: "a", title: "One", year: 1990, character: "Lead", department: "Acting", watched: true },
  { media_type: "movie", tmdb_id: 1, rating_key: "a", title: "One", year: 1990, job: "Director", department: "Directing", watched: true },
  { media_type: "movie", tmdb_id: 2, rating_key: "b", title: "Two", year: 1995, character: "Side", department: "Acting" },
  { media_type: "show", tmdb_id: 3, rating_key: "c", title: "Three", year: 2001, character: "Guest", department: "Acting" },
];

describe("personPageNew", () => {
  it("shows only role tabs that have credits", () => {
    assert.deepEqual(personRoleTabs(titles).map((t) => t.id), ["all", "cast", "director"]);
    assert.deepEqual(
      personRoleTabs([{ job: "Screenplay", department: "Writing" }]).map((t) => t.id),
      ["all", "writer"],
    );
  });

  it("filters the grid by role and groups credits per title", () => {
    assert.equal(personGridItems(titles, "all").length, 3);
    assert.deepEqual(personGridItems(titles, "director").map((t) => t.title), ["One"]);
    assert.equal(personCardRole(personGridItems(titles, "all")[0]), "1990 · Lead · Director");
  });

  it("builds facts, departments and stats", () => {
    const person = {
      birthday: "1915-05-06",
      place_of_birth: "City",
      deathday: "1985-10-10",
      known_for_department: "Acting",
      titles,
      in_library_count: 3,
      watched_count: 1,
    };
    assert.deepEqual(personFacts(person), ["Born 1915, City", "Died 1985", "Known for acting"]);
    assert.equal(personDepartments(person), "Actor · Director");
    assert.deepEqual(
      personStats(person).map((s) => [s.value, s.label]),
      [
        [3, "in your library"],
        [1, "you've watched"],
        [1, "as director"],
      ],
    );
  });

  it("picks only unwatched library movies to play", () => {
    assert.deepEqual(playableUnwatched(titles).map((t) => t.rating_key), ["b"]);
    assert.equal(pickRandom([], () => 0.5), null);
    assert.equal(pickRandom(["x", "y"], () => 0.99), "y");
  });

  it("words the beyond headline", () => {
    assert.equal(beyondHeadline("Name", 1), "Name made 1 more title that isn't in your collection");
    assert.equal(beyondHeadline("Name", 38), "Name made 38 more titles that aren't in your collection");
  });
});
