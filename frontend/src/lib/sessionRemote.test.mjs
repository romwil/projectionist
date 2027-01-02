import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  capabilityOn,
  captionCues,
  cueAtPlayhead,
  curatorNoteFrom,
  estimatePlayhead,
  formatPlayhead,
  joinSentence,
  openSessionBody,
  heldSentence,
  joinShareUrl,
  mayUseRemote,
  peopleHere,
  personInitial,
  remoteRole,
  roomRows,
  sendTargetHint,
  sendTargetRows,
  sessionLiveUrl,
  transportCommand,
} from "./sessionRemote.ts";

describe("session remote", () => {
  it("keeps the room list to names", () => {
    const rows = roomRows({
      rooms: [
        {
          id: "room-1",
          name: "Living Room",
          kind: "tv",
          rating_key: "secret",
          title: "Blade Runner",
        },
        { id: "", name: "Missing" },
        { name: "No id" },
      ],
    });
    assert.deepEqual(rows, [{ id: "room-1", name: "Living Room", kind: "tv" }]);
    assert.equal(JSON.stringify(rows).includes("Blade Runner"), false);
    assert.equal(JSON.stringify(rows).includes("secret"), false);
  });

  it("orders send targets as house screens then your devices", () => {
    const rows = sendTargetRows({
      targets: [
        {
          id: "phone-1",
          label: "Pocket",
          kind: "iphone",
          own: true,
          group: "yours",
          starts_now: false,
        },
        {
          id: "tv-1",
          label: "Living Room",
          kind: "tv",
          own: false,
          group: "house",
          starts_now: true,
        },
      ],
    });
    assert.deepEqual(
      rows.map((row) => row.id),
      ["tv-1", "phone-1"],
    );
    assert.equal(sendTargetHint(rows[0]), "Starts now");
    assert.equal(sendTargetHint(rows[1]), "Press Play there");
  });

  it("hides the film until a join is accepted", () => {
    assert.match(joinSentence("pending"), /Nothing about the film/);
    assert.equal(joinSentence("declined"), "Not now.");
    assert.equal(joinSentence("joined"), "");
    assert.equal(joinSentence("pending").includes("Blade Runner"), false);
  });

  it("estimates the playhead from the server clock", () => {
    assert.equal(estimatePlayhead(5000, 1000, 4000, "playing"), 8000);
    assert.equal(estimatePlayhead(5000, 1000, 9000, "paused"), 5000);
    assert.equal(formatPlayhead(65000), "1:05");
  });

  it("starts a session on a room and speaks the live channel", () => {
    assert.deepEqual(openSessionBody("room-1", "plex-78"), {
      screen_id: "room-1",
      rating_key: "plex-78",
      level: "off",
    });
    assert.deepEqual(transportCommand("pause"), { command: "pause" });
    assert.deepEqual(transportCommand("skip", -10), { command: "skip", s: -10 });
    assert.equal(
      sessionLiveUrl("sess-1", "https://films.example/remote/sess-1"),
      "wss://films.example/api/sessions/sess-1/live",
    );
    assert.equal(capabilityOn({ capabilities: { rooms: 1, session_object: 0 } }, "rooms"), true);
    assert.equal(capabilityOn({ capabilities: { rooms: 1 } }, "session_object"), false);
  });

  it("lets a guest use the remote only when the starter allows it", () => {
    const session = { owner_id: "owner-1", guests: ["guest-1"] };
    assert.equal(remoteRole(session, "owner-1"), "owner");
    assert.equal(remoteRole(session, "guest-1"), "guest");
    assert.equal(remoteRole(session, "screen-1"), "screen");
    assert.equal(mayUseRemote("guest", false), false);
    assert.equal(mayUseRemote("guest", true), true);
    assert.equal(mayUseRemote("owner", false), true);
    assert.equal(mayUseRemote("screen", false), true);
  });

  it("builds a join link and a Youth pause line without naming a rating key", () => {
    assert.equal(
      joinShareUrl("https://films.example/", "room-1", "abcd1234"),
      "https://films.example/settings/rooms?room=room-1&code=abcd1234",
    );
    assert.equal(joinShareUrl("https://films.example", "", "abcd1234"), "");
    assert.equal(personInitial("Sam"), "S");
    assert.equal(personInitial("  "), "");
    assert.equal(heldSentence(false, "PG-13"), "");
    assert.equal(
      heldSentence(true, "PG-13"),
      "Paused: this title is above the room's PG-13 limit.",
    );
    assert.equal(heldSentence(true, ""), "This room is paused for the rating limit.");
    assert.equal(heldSentence(true, "PG-13").includes("plex-78"), false);
  });

  it("reads handheld cues, a curator note, and who is here without inventing names", () => {
    const cues = captionCues({
      cues: [
        { start_ms: 1000, end_ms: 2500, text: "Hello there." },
        { start_ms: "nope", end_ms: 3, text: "skip" },
        { start_ms: 0, end_ms: 10, text: "  " },
      ],
    });
    assert.equal(cues.length, 1);
    assert.equal(cueAtPlayhead(cues, 1500), "Hello there.");
    assert.equal(cueAtPlayhead(cues, 2500), "");
    assert.equal(
      curatorNoteFrom({ curator_note: "Stay for the quiet scene." }),
      "Stay for the quiet scene.",
    );
    assert.equal(curatorNoteFrom({}), "");
    assert.deepEqual(
      peopleHere(["owner-1", "guest-1", "missing"], { "owner-1": "Alex", "guest-1": "Sam" }),
      [
        { id: "owner-1", name: "Alex" },
        { id: "guest-1", name: "Sam" },
      ],
    );
  });
});
