import assert from "node:assert/strict";
import test from "node:test";

import {
  chosenSubtitleTracks,
  groupSubtitleResults,
  releaseNameParts,
  subtitleResultNote,
} from "./subtitleSearch.ts";

const result = (id, extra = {}) => ({
  id,
  name: `The.Clockwork.Machine.1965.${id}`,
  source: "opensubtitles",
  language: "English",
  language_code: "en",
  hearing_impaired: false,
  hash_match: false,
  ...extra,
});

const stream = (id, extra = {}) => ({
  id,
  label: "English",
  language_code: "en",
  format: "srt",
  proxy_url: `/api/library/items/55/subtitles/${id}/file`,
  renderable: true,
  ...extra,
});

test("files matched to the video get their own heading, first", () => {
  const groups = groupSubtitleResults([result("a"), result("b", { hash_match: true })]);
  assert.deepEqual(
    groups.map((group) => [group.heading, group.rows.map((row) => row.id)]),
    [
      ["Matched to your file", ["b"]],
      ["Other files", ["a"]],
    ],
  );
});

test("without a match there is one plain heading, and none when nothing was found", () => {
  assert.deepEqual(
    groupSubtitleResults([result("a"), result("b")]).map((group) => group.heading),
    ["Files found"],
  );
  assert.deepEqual(groupSubtitleResults([]), []);
  assert.deepEqual(groupSubtitleResults(undefined), []);
});

test("rows without an id or a name are dropped", () => {
  assert.deepEqual(groupSubtitleResults([result(""), result("a", { name: " " }), null]), []);
});

test("the note says the language, and SDH when it is for the hard of hearing", () => {
  assert.equal(subtitleResultNote(result("a")), "English");
  assert.equal(subtitleResultNote(result("a", { hearing_impaired: true })), "English · SDH");
  assert.equal(subtitleResultNote(result("a", { language: "", hearing_impaired: true })), "SDH");
});

test("the chosen file is loaded again even when it replaces one at the same address", () => {
  const payload = { ok: true, stream_id: "cached-en", streams: [stream("cached-en"), stream("9")] };
  const first = chosenSubtitleTracks(payload, 1);
  const second = chosenSubtitleTracks(payload, 2);
  assert.equal(first.chosen.id, "cached-en");
  assert.equal(first.tracks.length, 2);
  assert.notEqual(first.chosen.proxyUrl, second.chosen.proxyUrl);
  assert.equal(first.chosen, first.tracks[0]);
  assert.equal(first.tracks[1].proxyUrl, "/api/library/items/55/subtitles/9/file");
});

test("a long name can break after a dot, a dash or an underscore, and loses nothing", () => {
  const name = "The.Clockwork_Machine-1965..GRP";
  assert.deepEqual(releaseNameParts(name), ["The.", "Clockwork_", "Machine-", "1965..", "GRP"]);
  assert.equal(releaseNameParts(".odd name.").join(""), ".odd name.");
});

test("nothing is chosen while Plex is still getting the file", () => {
  const { chosen, tracks } = chosenSubtitleTracks(
    { ok: true, stream_id: "", streams: [stream("9")] },
    1,
  );
  assert.equal(chosen, null);
  assert.equal(tracks.length, 1);
});
