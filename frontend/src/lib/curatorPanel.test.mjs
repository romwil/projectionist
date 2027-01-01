import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  cardWatchlistKey,
  curatorContextIcon,
  curatorContextLabel,
  curatorPanelIdentity,
  curatorPanelSuggestions,
  answerSources,
  extractMessageCards,
  extractMessageText,
  formatCardSubtitle,
  formatShortRuntime,
  serializeCuratorContext,
} from "./curatorPanel.ts";

describe("curatorPanel helpers", () => {
  it("serializes valid context payloads and omits invalid ones", () => {
    assert.deepEqual(
      serializeCuratorContext({
        type: "title",
        id: "rk-42",
        title: "Sample Feature",
        year: 1949,
        position_s: 325.9,
      }),
      {
        type: "title",
        id: "rk-42",
        title: "Sample Feature (1949)",
        position_s: 325,
      },
    );

    assert.equal(serializeCuratorContext(null), undefined);
    assert.equal(serializeCuratorContext({ type: "title", id: "   " }), undefined);
    assert.equal(
      serializeCuratorContext({ type: "page", id: "explore", position_s: -1 })?.position_s,
      undefined,
    );
  });

  it("formats context labels without duplicating the year", () => {
    assert.equal(
      curatorContextLabel({ type: "title", id: "1", title: "Sample Feature", year: 1949 }),
      "Sample Feature (1949)",
    );
    assert.equal(
      curatorContextLabel({ type: "title", id: "1", title: "Sample Feature (1949)", year: 1949 }),
      "Sample Feature (1949)",
    );
    assert.equal(curatorContextLabel({ type: "page", id: "explore" }), "explore");
  });

  it("maps context types to shipped Material Symbols subset icons", () => {
    assert.equal(curatorContextIcon("title"), "movie");
    assert.equal(curatorContextIcon("episode"), "tv");
    assert.equal(curatorContextIcon("channel"), "live_tv");
    assert.equal(curatorContextIcon("person"), "group");
    assert.equal(curatorContextIcon("page"), "explore");
  });

  it("resolves curator identity from persona and voice", () => {
    const id = curatorPanelIdentity(
      { curator_name: "Jefferson" },
      [{ id: "v1", is_default: true, name: "Classic", tagline: "Old-Hollywood loyalist" }],
    );
    assert.equal(id.name, "Jefferson");
    assert.equal(id.initial, "J");
    assert.equal(id.tagline, "Your curator · Old-Hollywood loyalist");
    assert.equal(id.placeholder, "Ask Jefferson…");

    const fallback = curatorPanelIdentity(null, []);
    assert.equal(fallback.name, "Your curator");
    assert.equal(fallback.placeholder, "Ask your curator…");
  });

  it("names the member's curator, or the other voice a conversation is held with", () => {
    const mine = { curatorName: "Roger", activeCuratorId: "v1" };
    const voices = [
      { id: "v1", is_default: true, name: "Classic" },
      { id: "v2", is_default: false, name: "Alden" },
    ];
    assert.equal(curatorPanelIdentity(null, voices, "v1", mine).name, "Roger");
    assert.equal(curatorPanelIdentity(null, voices, null, mine).name, "Roger");
    assert.equal(curatorPanelIdentity(null, voices, "gone", mine).name, "Roger");
    const other = curatorPanelIdentity(null, voices, "v2", mine);
    assert.equal(other.name, "Alden");
    assert.equal(other.placeholder, "Ask Alden…");
  });

  it("picks context suggestions and prefers server follow-ups when present", () => {
    assert.deepEqual(curatorPanelSuggestions({ type: "title", id: "1" }, []), [
      "Who's in it?",
      "Something shorter",
      "More like this",
    ]);

    const fromReply = curatorPanelSuggestions(
      { type: "title", id: "1" },
      [
        {
          id: "a1",
          role: "assistant",
          blocks: [
            { type: "text", content: "Here you go." },
            {
              type: "suggested_replies",
              items: ["Follow up A", { label: "Follow up B" }, "Follow up C", "Follow up D"],
            },
          ],
        },
      ],
    );
    assert.deepEqual(fromReply, ["Follow up A", "Follow up B", "Follow up C"]);
  });

  it("credits only pages with a web address", () => {
    const page = { title: "Example Film", url: "https://en.wikipedia.org/wiki/Example_Film", license: "CC BY-SA 4.0" };
    const blocks = [{ type: "text", content: "It matters." }, { type: "sources", items: [page, { title: "x", url: "javascript:alert(1)" }, null] }];
    assert.deepEqual(answerSources(blocks), [page]);
    assert.deepEqual(answerSources([{ type: "sources" }]), []);
    assert.deepEqual(answerSources(undefined), []);
  });

  it("extracts message text, title cards, runtime, and card metadata", () => {
    const msg = {
      id: "m1",
      role: "assistant",
      blocks: [
        { type: "text", content: "First paragraph." },
        {
          type: "title_cards",
          items: [
            {
              title: "Lighter Comedy",
              year: 1951,
              genres: ["Comedy"],
              runtime_minutes: 92,
              in_library: true,
              rating_key: "rk-9",
            },
          ],
        },
      ],
    };
    assert.equal(extractMessageText(msg), "First paragraph.");
    const cards = extractMessageCards(msg);
    assert.equal(cards.length, 1);
    assert.equal(formatShortRuntime(92), "1h 32m");
    assert.equal(formatCardSubtitle(cards[0]), "Comedy · 1h 32m · in your library");
    assert.equal(cardWatchlistKey(cards[0]), "rk:rk-9");
  });
});

describe("isMessageTruncated", () => {
  it("is true only when a text block is flagged truncated", async () => {
    const { isMessageTruncated } = await import("./curatorPanel.ts");
    assert.equal(isMessageTruncated({ role: "assistant", blocks: [{ type: "text", content: "a", truncated: true }] }), true);
    assert.equal(isMessageTruncated({ role: "assistant", blocks: [{ type: "text", content: "a" }] }), false);
    assert.equal(isMessageTruncated(null), false);
  });
});
