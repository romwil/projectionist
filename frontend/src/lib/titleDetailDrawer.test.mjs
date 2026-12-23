import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  shouldOpenTitleOverlayClick,
  titleDetailHrefFromTarget,
  titleDetailTargetFromItem,
  titleDetailTargetFromPurgeCandidate,
} from "./titleDetailDrawer.ts";

const componentsDir = join(dirname(fileURLToPath(import.meta.url)), "..", "components");

test("titleDetailTargetFromPurgeCandidate prefers tmdb id", () => {
  const candidate = {
    media_type: "movie",
    title: "Example HEVC Film",
    tmdb_id: 1018,
    rating_key: "plex-123",
  };
  assert.deepEqual(titleDetailTargetFromPurgeCandidate(candidate), {
    mediaType: "movie",
    itemId: "1018",
    idType: "tmdb",
  });
});

test("titleDetailTargetFromPurgeCandidate falls back to rating_key", () => {
  const candidate = {
    media_type: "movie",
    title: "Local Only",
    rating_key: "abc/1",
  };
  assert.deepEqual(titleDetailTargetFromPurgeCandidate(candidate), {
    mediaType: "movie",
    itemId: "abc/1",
    idType: "rating_key",
  });
});

test("titleDetailTargetFromItem resolves show tvdb id", () => {
  assert.deepEqual(
    titleDetailTargetFromItem({ media_type: "show", tvdb_id: 12345 }),
    { mediaType: "show", itemId: "12345", idType: "tvdb" },
  );
});

test("titleDetailTargetFromItem returns null when not linkable", () => {
  assert.equal(titleDetailTargetFromItem(null), null);
  assert.equal(titleDetailTargetFromItem({ media_type: "movie", title: "Nope" }), null);
});

test("titleDetailHrefFromTarget builds full-page route", () => {
  assert.equal(
    titleDetailHrefFromTarget({ mediaType: "movie", itemId: "78", idType: "tmdb" }),
    "/title/movie/78",
  );
  assert.equal(
    titleDetailHrefFromTarget({ mediaType: "movie", itemId: "abc/1", idType: "rating_key" }),
    "/title/movie/abc%2F1?id_type=rating_key",
  );
});

test("title sheet chat action closes the overlay", () => {
  const content = readFileSync(join(componentsDir, "TitleDetailContent.tsx"), "utf8");
  const cta = readFileSync(join(componentsDir, "TitleCtaBar.tsx"), "utf8");

  function sliceAfter(source, marker) {
    const index = source.indexOf(marker);
    assert.ok(index >= 0, `missing ${marker}`);
    return source.slice(index, index + 500);
  }

  const chatRow = sliceAfter(cta, 'testId="chat-about-title-link"');
  assert.match(chatRow, /onClick=\{onChatClick\}/);

  const chatMore = sliceAfter(cta, 'data-testid="chat-about-title-link-more"');
  assert.match(chatMore, /closeMore\(\)/);
  assert.match(chatMore, /onChatClick\?\.\(\)/);

  assert.match(content, /onChatClick=\{\(\) => overlay\?\.closeTitleDetail\?\.\(\)\}/);

  const addPrimary = content.slice(content.indexOf("addPrimary="), content.indexOf("askOwner="));
  const secondaryAdd = content.slice(content.indexOf("secondaryAdd="), content.indexOf("plexHref="));
  assert.match(addPrimary, /onClick: onRequestAdd/);
  assert.match(secondaryAdd, /onClick: onRequestAdd/);
  assert.doesNotMatch(addPrimary, /closeTitleDetail/);
  assert.doesNotMatch(secondaryAdd, /closeTitleDetail/);
});

test("shouldOpenTitleOverlayClick allows plain left clicks only", () => {
  assert.equal(shouldOpenTitleOverlayClick({ button: 0 }), true);
  assert.equal(shouldOpenTitleOverlayClick({ button: 1 }), false);
  assert.equal(shouldOpenTitleOverlayClick({ button: 0, metaKey: true }), false);
  assert.equal(shouldOpenTitleOverlayClick({ button: 0, ctrlKey: true }), false);
  assert.equal(shouldOpenTitleOverlayClick({ button: 0, shiftKey: true }), false);
  assert.equal(shouldOpenTitleOverlayClick({ button: 0, defaultPrevented: true }), false);
});

test("Open full page sits on the sheet header and closes the overlay on same-tab navigate", () => {
  const content = readFileSync(join(componentsDir, "TitleDetailContent.tsx"), "utf8");
  const drawer = readFileSync(join(componentsDir, "TitleDetailDrawer.tsx"), "utf8");
  const neighbors = readFileSync(join(componentsDir, "TitleNeighborsRails.tsx"), "utf8");
  const headerEnd = drawer.indexOf('className="title-detail-drawer-body"');
  const openIdx = drawer.indexOf("title-detail-open-full");
  assert.ok(openIdx > 0 && headerEnd > openIdx);
  assert.match(drawer.slice(0, headerEnd), /title-cta-primary title-detail-open-full/);
  assert.match(drawer.slice(0, headerEnd), /requestClose\(\)/);
  assert.doesNotMatch(content, /title-detail-open-full/);
  assert.doesNotMatch(content, /title-detail-drawer-full-link/);
  assert.match(neighbors, /hasSpecificStoryLink/);
  assert.doesNotMatch(neighbors, /Strong plot kinship/);
});
