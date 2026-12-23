import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { savedLibraryChatHref } from "./backNav.ts";
import {
  CHAT_SCROLL_REGION_CLASS,
  MESSAGE_CONTAINMENT_CLASSES,
  NEW_REPLY_CHIP_CLASS,
  PHONE_PLAY_MAX_LONG_EDGE,
  PHONE_PLAY_MAX_SHORT_EDGE,
  PHONE_PLAY_MAX_WIDTH,
  holdableShelfPages,
  isCompactPlayViewport,
  isHorizontallyContained,
  isPhonePlayViewport,
  messageTextContainmentStyle,
  pickResumeThread,
  resumeChipFromThread,
} from "./chatLayout.ts";

describe("chatLayout containment", () => {
  it("exposes stable class names for the transcript shell", () => {
    assert.equal(CHAT_SCROLL_REGION_CLASS, "chat-scroll-region");
    assert.equal(NEW_REPLY_CHIP_CLASS, "new-reply-chip");
    assert.ok(MESSAGE_CONTAINMENT_CLASSES.includes("message-contained"));
  });

  it("treats overflow clipping as horizontally contained", () => {
    assert.equal(isHorizontallyContained({ overflowX: "hidden" }), true);
    assert.equal(isHorizontallyContained({ overflowX: "clip" }), true);
    assert.equal(isHorizontallyContained({ overflow: "auto" }), true);
  });

  it("treats wrap + width bounds as contained", () => {
    assert.equal(
      isHorizontallyContained({
        overflowWrap: "anywhere",
        minWidth: "0",
        maxWidth: "100%",
      }),
      true,
    );
    assert.equal(isHorizontallyContained({ overflowWrap: "normal" }), false);
  });

  it("messageTextContainmentStyle returns viewport-safe defaults", () => {
    const style = messageTextContainmentStyle();
    assert.equal(isHorizontallyContained(style), true);
    assert.equal(style.overflowX, "clip");
    assert.equal(style.minWidth, "0");
  });
});

describe("phone play viewports and saved library links", () => {
  it("treats phone portrait and landscape as phone Play viewports", () => {
    assert.equal(PHONE_PLAY_MAX_WIDTH, 390);
    assert.equal(PHONE_PLAY_MAX_SHORT_EDGE, 500);
    assert.equal(PHONE_PLAY_MAX_LONG_EDGE, 932);
    // Legacy one-arg width-only (portrait reference / unknown height).
    assert.equal(isPhonePlayViewport(390), true);
    assert.equal(isPhonePlayViewport(844), false);
    assert.equal(isPhonePlayViewport(1024), false);
    // Explicit WxH: portrait and landscape iPhone-class stay phone.
    assert.equal(isPhonePlayViewport(390, 844), true);
    assert.equal(isPhonePlayViewport(844, 390), true);
    assert.equal(isPhonePlayViewport(932, 430), true);
    assert.equal(isPhonePlayViewport(1024, 768), false);
    assert.equal(isCompactPlayViewport(1024, 768), true);
    assert.equal(isCompactPlayViewport(1440, 900), false);
  });

  it("picks a resume chip for the latest other thread", () => {
    const resume = pickResumeThread(
      [
        { id: "empty-now", thread_title: "New chat" },
        { id: "last-night", thread_title: "Noir for Sunday" },
      ],
      "empty-now",
    );
    assert.equal(resume.id, "last-night");
    const chip = resumeChipFromThread(resume);
    assert.equal(chip.testId, "chat-resume-chip");
    assert.equal(chip.action.type, "resume");
    assert.equal(chip.action.threadId, "last-night");
    assert.match(chip.label, /Resume Noir for Sunday/);
  });

  it("builds a holdable shelf from saved library pages without inventing titles", () => {
    const shelf = holdableShelfPages(
      [
        { id: "p1", name: "Sunday stack" },
        { id: "", name: "skip" },
        { id: "p2", name: "  " },
        { id: "p3", name: "Keepers" },
      ],
      { limit: 2 },
    );
    assert.deepEqual(
      shelf.map((page) => page.id),
      ["p1", "p3"],
    );
  });

  it("links saved library pages into /chat?saved_library=", () => {
    const libraryJsx = readFileSync(new URL("../pages/LibraryPage.tsx", import.meta.url), "utf8");
    assert.match(savedLibraryChatHref("sunday-stack"), /\/chat\?saved_library=/);
    assert.doesNotMatch(libraryJsx, /\/\?saved_library=/);
    assert.match(libraryJsx, /savedLibraryChatHref\(/);
  });
});
