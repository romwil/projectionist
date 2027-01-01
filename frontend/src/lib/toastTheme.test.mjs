import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("toast colours", () => {
  it("the toast reads its colours from the theme, in both themes", () => {
    const css = readFileSync(join(root, "styles/30-toast.css"), "utf8");
    const tokens = readFileSync(join(root, "styles/01-tokens.css"), "utf8");
    assert.match(css, /\.toast\s*\{[^}]*color:\s*var\(--text\)/s);
    assert.match(css, /\.toast\s*\{[^}]*background:\s*var\(--surface-raised/s);
    assert.match(tokens, /html\[data-theme="lights-down"\][\s\S]*?--pj-text:\s*#efe6da/i);
    assert.match(tokens, /html\[data-theme="lights-up"\][\s\S]*?--pj-text:\s*#1a1612/i);
    assert.match(tokens, /html\[data-theme="lights-down"\][\s\S]*?--pj-s3:\s*#2d2620/i);
    assert.match(tokens, /html\[data-theme="lights-up"\][\s\S]*?--pj-s3:\s*#ffffff/i);
    assert.match(tokens, /html\[data-theme="lights-down"\][\s\S]*?--text:\s*var\(--pj-text\)/);
    assert.match(tokens, /html\[data-theme="lights-up"\][\s\S]*?--text:\s*var\(--pj-text\)/);
    assert.match(tokens, /html\[data-theme="lights-down"\][\s\S]*?--surface-raised:\s*var\(--pj-s3\)/);
    assert.match(tokens, /html\[data-theme="lights-up"\][\s\S]*?--surface-raised:\s*var\(--pj-s3\)/);
  });
});
