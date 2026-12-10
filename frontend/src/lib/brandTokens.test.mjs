import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";

/**
 * design/specs/brand.md, "Palette": the Marquee pairs hold WCAG contrast in
 * both themes. Read straight from 01-tokens.css so a token edit can't drift.
 */
const tokensPath = join(dirname(fileURLToPath(import.meta.url)), "..", "styles", "01-tokens.css");
const css = readFileSync(tokensPath, "utf8");

function block(selector) {
  const start = css.indexOf(`${selector} {`);
  assert.ok(start >= 0, `missing ${selector}`);
  const body = css.slice(start, css.indexOf("\n}", start));
  const vars = {};
  for (const [, name, value] of body.matchAll(/(--[\w-]+):\s*([^;]+);/g)) vars[name] = value.trim();
  return vars;
}

function hex(vars, name) {
  let value = vars[name];
  // Follow a token alias such as --accent-line: var(--accent-ink).
  for (let hop = 0; hop < 4 && /^var\((--[\w-]+)\)$/.test(value ?? ""); hop += 1) {
    value = vars[value.match(/^var\((--[\w-]+)\)$/)[1]];
  }
  assert.match(value ?? "", /^#[0-9a-f]{6}$/i, `${name} should be a hex colour, got ${value}`);
  return value;
}

function luminance(value) {
  const channels = [1, 3, 5].map((i) => parseInt(value.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a, b) {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

const THEMES = {
  "lights-down": block('html[data-theme="lights-down"]'),
  "lights-up": block('html[data-theme="lights-up"]'),
};
const TEXT = ["--text", "--muted", "--accent-ink", "--danger", "--success", "--warning"];
const GROUNDS = ["--bg", "--surface-2", "--surface-raised"];

describe("Marquee token contrast (brand.md)", () => {
  for (const [theme, vars] of Object.entries(THEMES)) {
    it(`${theme}: every text colour is ≥ 4.5:1 on bg, surface-2 and raised`, () => {
      for (const text of TEXT) {
        for (const ground of GROUNDS) {
          const ratio = contrast(hex(vars, text), hex(vars, ground));
          assert.ok(ratio >= 4.5, `${theme} ${text} on ${ground} is ${ratio.toFixed(2)}`);
        }
      }
    });

    it(`${theme}: button text on the accent is ≥ 4.5:1`, () => {
      const ratio = contrast(hex(vars, "--accent-text"), hex(vars, "--accent"));
      assert.ok(ratio >= 4.5, `${theme} accent-text on accent is ${ratio.toFixed(2)}`);
    });

    // Tangerine (brand.md, Update 2026-12-04): the bright Lights Up orange is a
    // large-fill colour only; thin lines use --accent-line, which must hold 3:1.
    it(`${theme}: thin accent lines and field borders are ≥ 3:1 against bg and surface-2`, () => {
      for (const name of ["--accent-line", "--border-field"]) {
        for (const ground of ["--bg", "--surface-2"]) {
          const ratio = contrast(hex(vars, name), hex(vars, ground));
          assert.ok(ratio >= 3, `${theme} ${name} vs ${ground} is ${ratio.toFixed(2)}`);
        }
      }
    });

    it(`${theme}: button text on the accent is dark (Tangerine: never white on orange)`, () => {
      assert.ok(contrast(hex(vars, "--accent-text"), "#000000") < 2, `${theme} accent-text should be a dark ink`);
    });
  }

  it("the default :root block matches Lights Down", () => {
    const root = block(":root");
    for (const name of ["--bg", "--accent", "--accent-ink", "--accent-line", "--text"]) {
      assert.equal(root[name], THEMES["lights-down"][name], name);
    }
  });
});

describe("Tangerine leaves no Marquee literals (brand.md, Update 2026-12-04)", () => {
  const OLD = /#ff6b3d|#e5532a|#ff8a63|#c9441a|#a63612|rgba\(\s*255\s*,\s*107\s*,\s*61/i;
  const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
  function walk(dir, out = []) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      if (entry.name === "node_modules" || entry.name === "dist") continue;
      const full = join(dir, entry.name);
      if (entry.isDirectory()) walk(full, out);
      else if (/\.(css|tsx?|svg|html|webmanifest)$/.test(entry.name)) out.push(full);
    }
    return out;
  }
  it("no stylesheet, component, SVG or page carries an old accent value", () => {
    const offenders = [...walk(join(root, "src")), ...walk(join(root, "public")), join(root, "index.html")]
      .filter((file) => !file.endsWith(".test.mjs"))
      .filter((file) => OLD.test(readFileSync(file, "utf8")));
    assert.deepEqual(offenders, []);
  });

  it("Brand v2 fonts are self-hosted and retired display/body font names are absent from src/", () => {
    const RETIRED_FONTS = new RegExp(["fraun" + "ces", "dm[\\s-]+sa" + "ns"].join("|"), "i");
    const offenders = walk(join(root, "src"))
      .filter((file) => !file.endsWith(".test.mjs"))
      .filter((file) => RETIRED_FONTS.test(readFileSync(file, "utf8")));
    assert.deepEqual(offenders, []);

    const fontsCss = readFileSync(join(root, "src", "styles", "00-fonts.css"), "utf8");
    for (const family of ["Big Shoulders Display", "Instrument Sans", "IBM Plex Mono", "IBM Plex Serif"]) {
      assert.ok(fontsCss.includes(`"${family}"`), `missing @font-face for ${family}`);
    }
    const fontFiles = readdirSync(join(root, "public", "fonts"));
    for (const required of [
      "big-shoulders-display-latin-700-normal.woff2",
      "instrument-sans-latin-400-normal.woff2",
      "ibm-plex-mono-latin-400-normal.woff2",
      "ibm-plex-serif-latin-400-italic.woff2",
      "OFL-big-shoulders-display.txt",
      "OFL-instrument-sans.txt",
      "OFL-ibm-plex-mono.txt",
      "OFL-ibm-plex-serif.txt",
    ]) {
      assert.ok(fontFiles.includes(required), `missing public/fonts/${required}`);
    }
  });
});
