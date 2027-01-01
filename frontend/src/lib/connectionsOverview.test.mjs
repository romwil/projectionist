import assert from "node:assert/strict";
import test from "node:test";
import { SUPPORTED_KIT_ICONS } from "../components/kit/KitIcon.tsx";
import { buildConnectionCards, connectionState, connectionsStatusLine } from "./connectionsOverview.ts";

test("state: not set up, needs a look, connected, not tested", () => {
  assert.deepEqual(connectionState(false, true), { tone: "mut", status: "Not set up" });
  assert.deepEqual(connectionState(true, true, "error"), { tone: "err", status: "Needs a look" });
  assert.deepEqual(connectionState(true, true), { tone: "ok", status: "Connected" });
  assert.deepEqual(connectionState(true, false), { tone: "warn", status: "Not tested" });
});

test("cards come in order and never show a key", () => {
  const cards = buildConnectionCards(
    {
      plex_url: "http://plex.example:32400",
      plex_token_set: true,
      tmdb_api_key_set: true,
      tmdb_enabled: true,
      llm_provider: "openai",
      llm_model: "model-x",
      llm_api_key_set: true,
      mail: { enabled: true, provider: "resend", from_email: "letters@example.test" },
      apprise: { enabled: false },
    },
    { plex: { certified: true }, tmdb: { certified: true } },
  );
  assert.deepEqual(cards.map((c) => c.id), [
    "plex",
    "radarr",
    "sonarr",
    "tmdb",
    "opensubtitles",
    "fanart",
    "tautulli",
    "mail",
    "llm",
    "apprise",
  ]);
  const byId = Object.fromEntries(cards.map((c) => [c.id, c]));
  assert.equal(byId.plex.status, "Connected");
  assert.deepEqual(byId.plex.rows, [["Server", "plex.example:32400"]]);
  assert.deepEqual(byId.tmdb.rows[1], ["Key", "Saved"]);
  assert.equal(byId.tmdb.status, "Connected");
  assert.equal(byId.opensubtitles.status, "Not set up");
  assert.deepEqual(byId.mail.rows, [["Sends with", "Resend · letters@example.test"]]);
  assert.equal(byId.llm.status, "Not tested");
  assert.equal(byId.apprise.status, "Not set up");
  assert.equal(byId.plex.actions.find((a) => a.kind === "sheet")?.sheet, "plex");
  for (const card of cards) {
    assert.ok(
      SUPPORTED_KIT_ICONS.includes(card.icon),
      `Expected SVG KitIcon for connection card "${card.id}" (icon "${card.icon}")`,
    );
  }
  assert.match(connectionsStatusLine(cards), /connected/);
});

test("a saved TMDB key does nothing until the owner turns it on", () => {
  const cards = buildConnectionCards({ tmdb_api_key_set: true }, { tmdb: { certified: true } });
  assert.equal(cards.find((card) => card.id === "tmdb").status, "Off");
});
