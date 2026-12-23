import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  buildLinkLoginRedirect,
  buildLinkQrUrl,
  formatCountdown,
  formatDeviceCode,
  isCompleteDeviceCode,
  normalizeDeviceCode,
  splitDeviceCodeChars,
} from "./deviceCode.ts";
import { resolveSafeNextPath } from "./loginScreen.ts";

describe("deviceCode helpers", () => {
  it("normalizes and formats 6-character codes as XXX-XXX", () => {
    assert.equal(normalizeDeviceCode("k7q-4zp"), "K7Q4ZP");
    assert.equal(normalizeDeviceCode(" k7q 4zp99 "), "K7Q4ZP");
    assert.equal(formatDeviceCode("k7q"), "K7Q");
    assert.equal(formatDeviceCode("k7q4"), "K7Q-4");
    assert.equal(formatDeviceCode("k7q-4zp"), "K7Q-4ZP");
  });

  it("splits codes into 6 display tiles", () => {
    assert.deepEqual(splitDeviceCodeChars("K7Q-4ZP"), ["K", "7", "Q", "4", "Z", "P"]);
    assert.deepEqual(splitDeviceCodeChars("K7"), ["K", "7", "", "", "", ""]);
  });

  it("validates complete codes against the unambiguous alphabet", () => {
    assert.equal(isCompleteDeviceCode("K7Q-4ZP"), true);
    assert.equal(isCompleteDeviceCode("k7q4zp"), true);
    assert.equal(isCompleteDeviceCode("K7Q-4Z"), false);
    assert.equal(isCompleteDeviceCode("K0Q-4ZP"), false);
    assert.equal(isCompleteDeviceCode("K1Q-4ZP"), false);
    assert.equal(isCompleteDeviceCode("KOQ-4ZP"), false);
    assert.equal(isCompleteDeviceCode("KIQ-4ZP"), false);
  });

  it("formats countdown seconds cleanly and clamps negatives", () => {
    assert.equal(formatCountdown(300), "5:00");
    assert.equal(formatCountdown(292), "4:52");
    assert.equal(formatCountdown(9), "0:09");
    assert.equal(formatCountdown(0), "0:00");
    assert.equal(formatCountdown(-15), "0:00");
    assert.equal(formatCountdown(Number.NaN), "0:00");
  });

  it("builds login redirects and QR URLs safely", () => {
    assert.equal(buildLinkLoginRedirect(""), "/login?next=%2Flink");
    assert.equal(
      buildLinkLoginRedirect("?code=K7Q-4ZP"),
      "/login?next=%2Flink%3Fcode%3DK7Q-4ZP",
    );
    assert.equal(
      buildLinkQrUrl("https://house.example/", "k7q4zp"),
      "https://house.example/link?code=K7Q-4ZP",
    );
  });
});

describe("resolveSafeNextPath", () => {
  it("prefers Router state.from over ?next when valid", () => {
    assert.equal(resolveSafeNextPath("/explore", "?next=%2Flink"), "/explore");
  });

  it("reads ?next internal paths including query strings", () => {
    assert.equal(
      resolveSafeNextPath(undefined, "?next=%2Flink%3Fcode%3DK7Q-4ZP"),
      "/link?code=K7Q-4ZP",
    );
  });

  it("rejects external, protocol-relative, backslash, and /login loop paths", () => {
    assert.equal(resolveSafeNextPath("https://evil.example", ""), null);
    assert.equal(resolveSafeNextPath("//evil.example/link", ""), null);
    assert.equal(resolveSafeNextPath("/\\evil.example", ""), null);
    assert.equal(resolveSafeNextPath("/login", ""), null);
    assert.equal(resolveSafeNextPath(undefined, "?next=%2Flogin%3Fnext%3D%2F"), null);
    assert.equal(resolveSafeNextPath(undefined, "?next=https%3A%2F%2Fevil.example"), null);
  });
});
