import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("kebab action flash", () => {
  it("confirmations use the one toast (system.md §2), not a menu flash", () => {
    const css = readFileSync(join(root, "styles/30-toast.css"), "utf8");
    assert.match(css, /\.toast\s*\{[^}]*background:\s*var\(--surface-raised\)/s);
    assert.match(css, /\.toast\s*\{[^}]*color:\s*var\(--text\)/s);
    const old = readFileSync(join(root, "styles/07-persona-editorial.css"), "utf8");
    assert.doesNotMatch(old, /\.menu-action-flash\s*\{/);
  });

  it("ShareActionMenu flashes confirmation outside the open menu", () => {
    const src = readFileSync(join(root, "components/ShareActionMenu.tsx"), "utf8");
    const flashHelper = readFileSync(join(root, "lib/householdSocial.ts"), "utf8");
    assert.match(src, /testId: "share-action-flash"/);
    assert.match(src, /libraryShareFlash\("copy"\)/);
    assert.match(flashHelper, /Private household library link copied\./);
    assert.match(src, /showFlash\(/);
    assert.match(src, /setOpen\(false\)/);
    assert.doesNotMatch(src, /share-action-status/);
  });

  it("PosterActionMenu uses the same flash toast pattern", () => {
    const src = readFileSync(join(root, "components/PosterActionMenu.tsx"), "utf8");
    assert.match(src, /testId: "poster-action-flash"/);
    assert.match(src, /flashStatus\(/);
    assert.doesNotMatch(src, /poster-action-status/);
  });
});
