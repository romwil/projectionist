import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import {
  clearTitleDetailCache,
  readCachedTitleDetail,
  titleDetailCacheKey,
  titleDetailPreviewFromItem,
  writeCachedTitleDetail,
} from "./titleDetailCache.ts";

const srcDir = join(dirname(fileURLToPath(import.meta.url)), "..");

test("cache key includes media type, id type and id", () => {
  assert.equal(titleDetailCacheKey("movie", 91001), "movie:tmdb:91001");
  assert.equal(titleDetailCacheKey("show", "rk-1", "rating_key"), "show:rating_key:rk-1");
  assert.equal(titleDetailCacheKey(undefined, 1), "");
  assert.equal(titleDetailCacheKey("movie", ""), "");
});

test("cache stores, evicts on null and clears", () => {
  clearTitleDetailCache();
  const key = titleDetailCacheKey("movie", 1);
  assert.equal(readCachedTitleDetail(key), null);
  writeCachedTitleDetail(key, { title: "Sample Film" });
  assert.equal(readCachedTitleDetail(key)?.title, "Sample Film");
  writeCachedTitleDetail(key, null);
  assert.equal(readCachedTitleDetail(key), null);
  writeCachedTitleDetail(key, { title: "Sample Film" });
  clearTitleDetailCache();
  assert.equal(readCachedTitleDetail(key), null);
});

test("cache keeps the most recent 40 titles", () => {
  clearTitleDetailCache();
  for (let i = 0; i < 45; i += 1) writeCachedTitleDetail(titleDetailCacheKey("movie", i), { title: `T${i}` });
  assert.equal(readCachedTitleDetail(titleDetailCacheKey("movie", 0)), null);
  assert.equal(readCachedTitleDetail(titleDetailCacheKey("movie", 4)), null);
  assert.equal(readCachedTitleDetail(titleDetailCacheKey("movie", 5))?.title, "T5");
  assert.equal(readCachedTitleDetail(titleDetailCacheKey("movie", 44))?.title, "T44");
  clearTitleDetailCache();
});

test("preview takes title, year and poster from a card", () => {
  assert.deepEqual(
    titleDetailPreviewFromItem({ title: "Sample Film", year: 2024, poster_url: "/p.jpg", media_type: "movie", rating_key: "rk-1", tmdb_id: 5 }),
    { title: "Sample Film", year: 2024, posterUrl: "/p.jpg", mediaType: "movie", itemId: "rk-1" },
  );
  assert.equal(titleDetailPreviewFromItem({ media_type: "movie", tmdb_id: 5 }), null);
  assert.equal(titleDetailPreviewFromItem(null), null);
  assert.equal(titleDetailPreviewFromItem({ title: "Show", media_type: "show", year: "" }).year, null);
});

test("drawer paints the card preview while loading and prefetches its chunk", () => {
  const drawer = readFileSync(join(srcDir, "components", "TitleDetailDrawer.tsx"), "utf8");
  assert.match(drawer, /title-detail-drawer-preview/);
  const provider = readFileSync(join(srcDir, "components", "TitleDetailOverlayProvider.tsx"), "utf8");
  assert.match(provider, /titleDetailPreviewFromItem/);
  assert.match(provider, /prefetchWhenIdle\(loadTitleDetailDrawer\)/);
});

test("title detail hook paints from the session cache and deletes clear it", () => {
  const hook = readFileSync(join(srcDir, "hooks", "useTitleDetail.ts"), "utf8");
  assert.match(hook, /readCachedTitleDetail/);
  const interactions = readFileSync(join(srcDir, "hooks", "useTitleDetailInteractions.ts"), "utf8");
  assert.match(interactions, /clearTitleDetailCache\(\)/);
});
