import assert from "node:assert/strict";
import test from "node:test";
import {
  askedFrom,
  askedWhat,
  askedWhen,
  codeDigits,
  recoveryFile,
  signedInWith,
  spacedKey,
} from "./ownerCode.ts";

test("a pasted code keeps its six digits", () => {
  assert.equal(codeDigits("123 456"), "123456");
  assert.equal(codeDigits("12345678"), "123456");
  assert.equal(codeDigits("abc"), "");
});

test("says what is asking, where from and when", () => {
  assert.equal(askedWhat({ kind: "tv", label: "Living room" }), "Apple TV · “Living room”");
  assert.equal(askedWhat({ kind: "browser", label: "Browser" }), "Browser");
  assert.equal(askedWhat({ kind: "mac", label: "Sam’s MacBook" }), "Mac app · “Sam’s MacBook”");
  assert.equal(askedFrom({ asked_from: "home" }), "Your home network");
  assert.equal(askedFrom({ asked_from: "outside" }), "Outside your home");
  assert.equal(askedFrom({ asked_from: "unknown" }), "We can’t tell");
  assert.equal(askedWhen(1000, 1_030_000), "Just now");
  assert.equal(askedWhen(1000, 1_130_000), "2 min ago");
});

test("names the sign-in, spaces the key, and writes every recovery code", () => {
  assert.equal(signedInWith("plex_pin"), "Plex");
  assert.equal(signedInWith("oidc"), "single sign-on");
  assert.equal(spacedKey("ABCDEFGHIJ"), "ABCD EFGH IJ");
  const file = recoveryFile(["aaaa-bbbb", "cccc-dddd"], "host.test");
  assert.match(file, /host\.test/);
  assert.match(file, /aaaa-bbbb\ncccc-dddd/);
});
