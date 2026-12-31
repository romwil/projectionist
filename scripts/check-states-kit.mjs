#!/usr/bin/env node
/**
 * Fail on new "Loading…" literals and new *-empty / *-error / *-spinner / *-skel
 * class names outside frontend/src/components/states/.
 * Existing uses live in scripts/states-kit-allow.json.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(root, "frontend/src");
const allowPath = join(root, "scripts/states-kit-allow.json");
const KIT = "frontend/src/components/states/";
const CLASS_RE = /\b([A-Za-z][\w-]*-(?:empty|error|spinner|skel))\b/g;
const LOADING = "Loading…";

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const path = join(dir, name);
    const st = statSync(path);
    if (st.isDirectory()) walk(path, out);
    else if (/\.(tsx|ts|css|jsx|js)$/.test(name)) out.push(path);
  }
  return out;
}

function collect() {
  const loading = [];
  const classes = [];
  for (const path of walk(src)) {
    const rel = relative(root, path).replaceAll("\\", "/");
    if (rel.startsWith(KIT)) continue;
    const text = readFileSync(path, "utf8");
    if (text.includes(LOADING)) loading.push(rel);
    const found = new Set();
    for (const match of text.matchAll(CLASS_RE)) found.add(match[1]);
    for (const name of found) classes.push(`${rel}::${name}`);
  }
  loading.sort();
  classes.sort();
  return { loading, classes };
}

const write = process.argv.includes("--write-allow");
const found = collect();
if (write) {
  const { writeFileSync } = await import("node:fs");
  writeFileSync(allowPath, `${JSON.stringify(found, null, 2)}\n`);
  console.log(`Wrote ${allowPath} (${found.loading.length} Loading… files, ${found.classes.length} class uses)`);
  process.exit(0);
}

const allow = JSON.parse(readFileSync(allowPath, "utf8"));
const allowLoading = new Set(allow.loading || []);
const allowClasses = new Set(allow.classes || []);
const extraLoading = found.loading.filter((item) => !allowLoading.has(item));
const extraClasses = found.classes.filter((item) => !allowClasses.has(item));
if (extraLoading.length || extraClasses.length) {
  if (extraLoading.length) {
    console.error("New Loading… outside the states kit:");
    for (const item of extraLoading) console.error(`  ${item}`);
  }
  if (extraClasses.length) {
    console.error("New empty/error/spinner/skel class names outside the states kit:");
    for (const item of extraClasses) console.error(`  ${item}`);
  }
  process.exit(1);
}
console.log("States kit check passed.");
