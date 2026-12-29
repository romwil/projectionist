import assert from "node:assert/strict";
import test from "node:test";
import { episodeInfo, filmInfo } from "./titleInfo.ts";

test("a film: story, facts in order, and cast with roles", () => {
  const info = filmInfo({
    overview: " A keeper finds an old signal. ",
    release_date: "2022-10-14",
    year: 2022,
    genres: ["Mystery", "Drama"],
    runtime_minutes: 128,
    content_rating: "PG-13",
    rating: 8.14,
    original_language: "en",
    countries: ["Canada"],
    credits: [
      { name: "Elena Vance", department: "Directing", job: "Director" },
      { name: "Samira Cole", department: "Acting", character: "Mara", profile_url: "/p/1.jpg" },
    ],
    reason: { sentence: "You liked Salt Fog." },
  });
  assert.equal(info.story, "A keeper finds an old signal.");
  assert.equal(info.reason, "You liked Salt Fog.");
  const facts = Object.fromEntries(info.facts);
  assert.match(facts.Released, /2022/);
  assert.equal(facts.Director, "Elena Vance");
  assert.equal(facts.Genre, "Mystery, Drama");
  assert.equal(facts.Runs, "2h 8m");
  assert.equal(facts.Rated, "PG-13");
  assert.equal(facts.Score, "TMDB 8.1");
  assert.equal(facts.Country, "Canada");
  assert.equal("Collection" in facts, false);
  assert.deepEqual(info.people, [
    { name: "Samira Cole", role: "Mara", photo: "/p/1.jpg", initials: "SC" },
  ]);
});

test("a film the server knows little about shows no empty rows", () => {
  const info = filmInfo({ title: "Quiet Pier", year: 1956 });
  assert.equal(info.story, "");
  assert.deepEqual(info.people, []);
  assert.deepEqual(info.facts.map(([label]) => label), ["Released"]);
  assert.match(info.facts[0][1], /1956/);
});

test("an episode: its own story, its show, and guest stars", () => {
  const info = episodeInfo({
    episode: { summary: "The tower goes quiet.", runtime_minutes: 48, air_date: "2021-03-05" },
    show: { title: "Signal Tower", genres: ["Drama"] },
    directors: [{ name: "Ada Reyes" }],
    writers: [{ name: "Tom Hale" }, { name: "Ida Moss" }],
    guest_stars: [{ name: "Owen Brooks", character: "Caleb" }, { name: "" }],
  });
  const facts = Object.fromEntries(info.facts);
  assert.equal(info.story, "The tower goes quiet.");
  assert.equal(facts.Show, "Signal Tower");
  assert.match(facts.Aired, /2021/);
  assert.equal(facts.Writer, "Tom Hale, Ida Moss");
  assert.equal(info.peopleHeading, "Guest stars");
  assert.deepEqual(info.people.map((person) => person.name), ["Owen Brooks"]);
  assert.deepEqual(episodeInfo({}).facts, []);
});
