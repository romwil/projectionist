import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const overviewCss = readFileSync(join(here, "../styles/55-year-in-review.css"), "utf8");
const cardsCss = readFileSync(join(here, "../styles/63-year-in-review-cards.css"), "utf8");
const shareSrc = readFileSync(join(here, "./yearInReviewShare.ts"), "utf8");

function ruleBody(css, selector) {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`${escaped}\\s*\\{([^}]+)\\}`));
  assert.ok(match, `expected ${selector} rule`);
  return match[1];
}

describe("Year in review curator voice", () => {
  it("sets .yir-quote in IBM Plex Serif italic with a tungsten rule", () => {
    const body = ruleBody(overviewCss, ".yir-quote");
    assert.match(body, /font-family:\s*var\(--pj-font-voice\)/);
    assert.match(body, /font-style:\s*italic/);
    assert.match(body, /border-left:\s*3px solid var\(--pj-accent\)/);
    assert.doesNotMatch(body, /font-family:\s*var\(--font-display\)/);
  });

  it("keeps the attribution in Instrument Sans", () => {
    const body = ruleBody(overviewCss, ".yir-quote-attr");
    assert.match(body, /font-family:\s*var\(--pj-font-ui/);
    assert.match(body, /font-style:\s*normal/);
  });

  it("drops the faked italic on the display headline emphasis", () => {
    const body = ruleBody(overviewCss, ".yir-big em");
    assert.match(body, /font-style:\s*normal/);
    assert.doesNotMatch(body, /font-style:\s*italic/);
  });

  it("sets recommendation reasons in the voice face", () => {
    const body = ruleBody(cardsCss, ".yir-rec-reason--quote");
    assert.match(body, /font-family:\s*var\(--pj-font-voice\)/);
    assert.match(body, /font-style:\s*italic/);
  });

  it("clamps phone quotes to five lines", () => {
    assert.match(overviewCss, /@media \(max-width: 720px\)/);
    const phone = overviewCss.slice(overviewCss.indexOf("@media (max-width: 720px)"));
    assert.match(phone, /\.yir-quote-text\s*\{[^}]*-webkit-line-clamp:\s*5/);
    assert.doesNotMatch(phone, /\.yir-quote\s*\{[^}]*-webkit-line-clamp:\s*5/);
  });

  it("draws the share quote in the voice face after loading it", () => {
    assert.match(shareSrc, /readToken\(rootStyle, "--pj-font-voice"\)/);
    assert.match(shareSrc, /document\.fonts\.load\(`italic 22px \$\{voiceFace\}`\)/);
    assert.match(shareSrc, /ctx\.font = `italic 22px \$\{fontVoice\}`/);
    assert.doesNotMatch(shareSrc, /ctx\.font = `500 22px \$\{fontDisplay\}`/);
  });
});
