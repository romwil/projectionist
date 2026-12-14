import assert from "node:assert/strict";
import test from "node:test";

import {
  AUTO_QUALITY_STORAGE_KEY,
  createAutoStallTracker,
  formatQualityStepDownToast,
  isCellularPhoneConnection,
  nextLowerQualityStep,
  normalizeQualityMetadata,
  readAutoQualityPreference,
  writeAutoQualityPreference,
} from "./qualityMenu.ts";

function withMockStorage(fn) {
  const map = new Map();
  const prev = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: {
      getItem: (k) => (map.has(k) ? map.get(k) : null),
      setItem: (k, v) => map.set(k, String(v)),
      removeItem: (k) => map.delete(k),
    },
  });
  try {
    fn(map);
  } finally {
    if (prev) Object.defineProperty(globalThis, "localStorage", prev);
    else delete globalThis.localStorage;
  }
}

test("normalizeQualityMetadata keeps summary and steps and supplies fallback", () => {
  const meta = normalizeQualityMetadata({
    current: "original",
    source_summary: "4K HDR",
    delivery: "remux",
    summary: "Original · 4K HDR · remux",
    available: [
      { id: "original", label: "Original", short_label: "Original" },
      { id: "1080p", label: "1080p · 8 Mbps", short_label: "1080p", height: 1080, bitrate_kbps: 8000 },
      { id: "720p", label: "720p · 4 Mbps", short_label: "720p", height: 720, bitrate_kbps: 4000 },
    ],
  });
  assert.equal(meta.summary, "Original · 4K HDR · remux");
  assert.deepEqual(
    meta.available.map((s) => s.id),
    ["original", "1080p", "720p"],
  );

  const fallback = normalizeQualityMetadata(null, "remux");
  assert.equal(fallback.current, "original");
  assert.equal(fallback.summary, "Original · remux");
  assert.equal(fallback.available.length, 1);

  // Backend build_quality_metadata emits `steps` and `source` (plus `available` / `source_summary`).
  const fromBackendShape = normalizeQualityMetadata({
    current: "original",
    source: "1080p",
    delivery: "remux",
    summary: "Original · 1080p · remux",
    steps: [
      { id: "original", label: "Original", short_label: "Original" },
      { id: "1080p", label: "1080p · 8 Mbps", short_label: "1080p", height: 1080, bitrate_kbps: 8000 },
      { id: "720p", label: "720p · 4 Mbps", short_label: "720p", height: 720, bitrate_kbps: 4000 },
      { id: "480p", label: "480p · 1.5 Mbps", short_label: "480p", height: 480, bitrate_kbps: 1500 },
    ],
  });
  assert.equal(fromBackendShape.source_summary, "1080p");
  assert.deepEqual(
    fromBackendShape.available.map((s) => s.id),
    ["original", "1080p", "720p", "480p"],
  );
  assert.equal(nextLowerQualityStep(fromBackendShape)?.id, "1080p");
});

test("nextLowerQualityStep walks the ladder down to the floor", () => {
  const meta = normalizeQualityMetadata({
    current: "original",
    delivery: "remux",
    available: [
      { id: "original", label: "Original", short_label: "Original" },
      { id: "1080p", label: "1080p · 8 Mbps", short_label: "1080p" },
      { id: "720p", label: "720p · 4 Mbps", short_label: "720p" },
      { id: "480p", label: "480p · 1.5 Mbps", short_label: "480p" },
    ],
  });
  assert.equal(nextLowerQualityStep(meta)?.id, "1080p");
  assert.equal(nextLowerQualityStep({ ...meta, current: "1080p" })?.id, "720p");
  assert.equal(nextLowerQualityStep({ ...meta, current: "720p" })?.id, "480p");
  assert.equal(nextLowerQualityStep({ ...meta, current: "480p" }), null);
});

test("formatQualityStepDownToast formats clear step-down copy", () => {
  assert.equal(
    formatQualityStepDownToast({ id: "720p", short_label: "720p", label: "720p · 4 Mbps" }),
    "Lowered to 720p to keep playing",
  );
  assert.equal(
    formatQualityStepDownToast({ id: "1080p", short_label: "1080p", label: "1080p · 8 Mbps" }),
    "Lowered to 1080p to keep playing",
  );
});

test("createAutoStallTracker triggers only on two stalls inside a rolling 60 s window", () => {
  const tracker = createAutoStallTracker({ windowMs: 60_000, threshold: 2 });
  assert.equal(tracker.recordStall(1_000), false);
  assert.equal(tracker.count(1_000), 1);
  // 65 s later: first stall expired.
  assert.equal(tracker.recordStall(66_000), false);
  assert.equal(tracker.count(66_000), 1);
  // 20 s later: second stall inside 60 s window triggers and resets.
  assert.equal(tracker.recordStall(86_000), true);
  assert.equal(tracker.count(86_000), 0);
});

test("isCellularPhoneConnection and Auto preference persistence", () => {
  assert.equal(isCellularPhoneConnection({ phone: true, connection: { type: "cellular" } }), true);
  assert.equal(isCellularPhoneConnection({ phone: false, connection: { type: "cellular" } }), false);
  assert.equal(isCellularPhoneConnection({ phone: true, connection: { type: "wifi" } }), false);
  assert.equal(isCellularPhoneConnection({ phone: true, connection: { effectiveType: "3g" } }), true);

  withMockStorage((map) => {
    assert.equal(readAutoQualityPreference({ phone: true, connection: { type: "cellular" } }), true);
    assert.equal(readAutoQualityPreference({ phone: false, connection: { type: "wifi" } }), false);

    writeAutoQualityPreference(true);
    assert.equal(map.get(AUTO_QUALITY_STORAGE_KEY), "true");
    assert.equal(readAutoQualityPreference({ phone: false, connection: { type: "wifi" } }), true);

    writeAutoQualityPreference(false);
    assert.equal(readAutoQualityPreference({ phone: true, connection: { type: "cellular" } }), false);
  });
});
