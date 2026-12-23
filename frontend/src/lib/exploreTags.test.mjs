import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

import {
  buildExploreTagQueryString,
  nearbyHeadingForKind,
  parseExploreTagSearchParams,
  serializeExploreTagSearchParams,
  tagKindEyebrow,
} from "../api/exploreTags.ts";
import { exploreTagPath, slugifyTag } from "./browseLinks.js";
import { pageTitleFor } from "./routeTitles.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

describe("exploreTags helpers", () => {
  it("parses and serializes URL search params cleanly", () => {
    const defaults = parseExploreTagSearchParams(new URLSearchParams(""));
    assert.deepEqual(defaults, {
      type: "all",
      maxRuntime: null,
      unseen: false,
      sort: "popular",
    });
    assert.equal(serializeExploreTagSearchParams(defaults).toString(), "");

    const parsed = parseExploreTagSearchParams(
      new URLSearchParams("type=movie&max_runtime=100&unseen=true&sort=rating"),
    );
    assert.deepEqual(parsed, {
      type: "movie",
      maxRuntime: 100,
      unseen: true,
      sort: "rating",
    });

    const serialized = serializeExploreTagSearchParams(parsed);
    assert.equal(serialized.get("type"), "movie");
    assert.equal(serialized.get("max_runtime"), "100");
    assert.equal(serialized.get("unseen"), "true");
    assert.equal(serialized.get("sort"), "rating");
  });

  it("ignores invalid query parameter values safely", () => {
    const parsed = parseExploreTagSearchParams(
      new URLSearchParams("type=podcast&max_runtime=-5&unseen=nope&sort=bogus"),
    );
    assert.deepEqual(parsed, {
      type: "all",
      maxRuntime: null,
      unseen: false,
      sort: "popular",
    });
  });

  it("builds API query strings omitting defaults", () => {
    assert.equal(buildExploreTagQueryString({}), "");
    assert.equal(
      buildExploreTagQueryString({
        type: "show",
        max_runtime: 100,
        unseen: true,
        sort: "year",
        limit: 28,
        offset: 28,
      }),
      "?type=show&max_runtime=100&unseen=true&sort=year&limit=28&offset=28",
    );
  });

  it("maps tag kinds to eyebrows and nearby headings", () => {
    assert.equal(tagKindEyebrow("mood"), "Mood");
    assert.equal(tagKindEyebrow("genre"), "Genre");
    assert.equal(tagKindEyebrow("decade"), "Decade");
    assert.equal(tagKindEyebrow("studio"), "Studio");
    assert.equal(tagKindEyebrow("person"), "Person");

    assert.equal(nearbyHeadingForKind("mood"), "Nearby moods");
    assert.equal(nearbyHeadingForKind("genre"), "Nearby genres");
    assert.equal(nearbyHeadingForKind("decade"), "Nearby decades");
    assert.equal(nearbyHeadingForKind("studio"), "Nearby studios");
    assert.equal(nearbyHeadingForKind("person"), "Nearby people");
  });

  it("builds canonical explore tag paths and route titles", () => {
    assert.equal(slugifyTag("Rainy-day comfort"), "rainy-day-comfort");
    assert.equal(slugifyTag("Sci-Fi"), "sci-fi");
    assert.equal(exploreTagPath("mood", "Rainy-day comfort"), "/explore/tag/mood/rainy-day-comfort");
    assert.equal(exploreTagPath("genre", "Sci-Fi"), "/explore/tag/genre/sci-fi");
    assert.equal(exploreTagPath("studio", "Studio North"), "/explore/tag/studio/studio-north");
    assert.equal(exploreTagPath("mood", ""), null);
    assert.equal(pageTitleFor("/explore/tag/mood/rainy-day-comfort"), "Rainy Day Comfort — Explore");
  });

  it("uses design tokens only in 50-explore-tag.css", () => {
    const cssPath = path.resolve(__dirname, "../styles/50-explore-tag.css");
    const css = fs.readFileSync(cssPath, "utf8");
    const stripped = css.replace(/\/\*[\s\S]*?\*\//g, "");
    assert.equal(/#[0-9a-fA-F]{3,8}\b/.test(stripped), false, "no #hex literals allowed");
    assert.equal(/\brgba?\s*\(/i.test(stripped), false, "no rgb()/rgba() literals allowed");
    assert.equal(/\bhsla?\s*\(/i.test(stripped), false, "no hsl()/hsla() literals allowed");
  });
});
