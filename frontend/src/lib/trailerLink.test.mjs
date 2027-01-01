import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";

import { trailerPageUrl } from "./trailerLink.ts";

const src = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (path) => readFileSync(join(src, path), "utf8");

describe("Trailer link", () => {
  it("opens the title's own trailer page on TMDB", () => {
    assert.equal(
      trailerPageUrl({ media_type: "movie", tmdb_id: 42 }),
      "https://www.themoviedb.org/movie/42/videos?active_nav_item=Trailers",
    );
    for (const media_type of ["show", "tv", "series"]) {
      assert.equal(
        trailerPageUrl({ media_type, tmdb_id: "77" }),
        "https://www.themoviedb.org/tv/77/videos?active_nav_item=Trailers",
      );
    }
  });

  it("is empty without a usable TMDB number, or for an episode", () => {
    for (const item of [
      null,
      undefined,
      {},
      { media_type: "movie" },
      { media_type: "movie", rating_key: "9" },
      { media_type: "movie", tmdb_id: 0 },
      { media_type: "movie", tmdb_id: -3 },
      { media_type: "movie", tmdb_id: "42/../x" },
      { media_type: "episode", tmdb_id: 42 },
      { tmdb_id: 42 },
    ]) {
      assert.equal(trailerPageUrl(item), "");
    }
  });

  for (const path of [
    "components/PosterOverlayControls.tsx",
    "components/TitleCtaBar.tsx",
    "components/title/TitleActions.tsx",
  ]) {
    it(`${path} opens it in a new tab and says so`, () => {
      const source = read(path);
      assert.match(source, /href=\{trailerHref\}/);
      assert.match(source, /target="_blank"/);
      assert.match(source, /rel="noopener noreferrer"/);
      assert.match(source, /opens in a new tab|TITLE_CTA_COPY\.trailer\.tooltip/);
    });
  }
});
