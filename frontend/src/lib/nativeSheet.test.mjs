import assert from "node:assert/strict";
import test from "node:test";
import { nativeSheetDone, nativeSheetTitle, readNativeSheet } from "./nativeSheet.ts";

test("readNativeSheet needs native=1, a known kind, and a challenge", () => {
  assert.equal(readNativeSheet("?native=1&kind=mac"), null);
  const sheet = readNativeSheet("?native=1&kind=mac&label=Desk&code_challenge=abc&state=s1");
  assert.deepEqual(sheet, {
    kind: "mac",
    label: "Desk",
    code_challenge: "abc",
    state: "s1",
  });
});

test("sheet copy names the device", () => {
  assert.equal(nativeSheetTitle("iphone"), "Sign in to set up this iPhone");
  assert.match(nativeSheetDone("mac"), /This Mac is set up/);
});
