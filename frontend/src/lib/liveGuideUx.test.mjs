import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  formatGuideCellTime,
  guideWheelPageDelta,
  guideEmptyRowSentence,
  guideThemeLine,
  isHairlineGuideFiller,
  jumpToNowScrollLeft,
  nextGuideHorizonHours,
  shouldTuneOnCellActivate,
  GUIDE_HORIZON_CAP_HOURS,
  GUIDE_HORIZON_INITIAL_HOURS,
} from "./liveGuideUx.ts";

describe("formatGuideCellTime", () => {
  it("uses ◂ ends for in-progress airings", () => {
    const nowMs = Date.UTC(2026, 10, 1, 20, 30, 0);
    const program = {
      title: "Heat",
      start: nowMs / 1000 - 1800,
      stop: nowMs / 1000 + 3600,
    };
    const label = formatGuideCellTime(program, { nowMs });
    assert.match(label, /^◂ ends /);
  });

  it("keeps a normal range for future shows", () => {
    const nowMs = Date.UTC(2026, 10, 1, 18, 0, 0);
    const program = {
      title: "Heat",
      start: nowMs / 1000 + 3600,
      stop: nowMs / 1000 + 7200,
    };
    const label = formatGuideCellTime(program, { nowMs });
    assert.doesNotMatch(label, /◂/);
    assert.ok(label.includes("–") || label.includes("-"));
  });
});

describe("hairline fillers and empty rows", () => {
  it("marks sub-15m flex as hairline", () => {
    assert.equal(
      isHairlineGuideFiller({ isFlex: true, start: 100, stop: 100 + 10 * 60 }),
      true,
    );
    assert.equal(
      isHairlineGuideFiller({ isFlex: true, start: 100, stop: 100 + 20 * 60 }),
      false,
    );
    assert.equal(isHairlineGuideFiller({ title: "Heat", start: 1, stop: 100 }), false);
  });

  it("explains empty and Youth-skipped rows", () => {
    assert.match(guideEmptyRowSentence({ name: "Noir" }), /Noir/);
    assert.match(
      guideEmptyRowSentence({ name: "Kids", youth_skipped: true }),
      /Youth/i,
    );
    assert.match(
      guideEmptyRowSentence({ name: "X", poolNotice: "Only one title." }),
      /Only one title/,
    );
  });
});

describe("theme line and horizon", () => {
  it("composes genre AND decade when both are set", () => {
    const line = guideThemeLine({
      name: "Noir Nights",
      craft_filters: { genres: ["Crime"], decade: 1940 },
    });
    assert.match(line, /Noir Nights/);
    assert.match(line, /Crime/i);
    assert.match(line, /1940/);
  });

  it("extends 6 → 9 → 12 and stops", () => {
    assert.equal(nextGuideHorizonHours(GUIDE_HORIZON_INITIAL_HOURS), 9);
    assert.equal(nextGuideHorizonHours(9), GUIDE_HORIZON_CAP_HOURS);
    assert.equal(nextGuideHorizonHours(GUIDE_HORIZON_CAP_HOURS), null);
  });

  it("jumps now to about one-fifth in", () => {
    assert.equal(jumpToNowScrollLeft({ nowX: 500, viewportWidth: 500 }), 400);
  });
});

describe("select ≠ tune", () => {
  it("tunes only on second activation of the same cell", () => {
    assert.equal(
      shouldTuneOnCellActivate({ focusedKey: "", cellKey: "c1:1:Heat" }),
      false,
    );
    assert.equal(
      shouldTuneOnCellActivate({ focusedKey: "c1:1:Heat", cellKey: "c1:1:Heat" }),
      true,
    );
    assert.equal(
      shouldTuneOnCellActivate({
        focusedKey: "c1:1:Heat",
        cellKey: "c1:2:Other",
        forceTune: true,
      }),
      true,
    );
  });
});

describe("guideWheelPageDelta", () => {
  const flat = { scrollTop: 0, scrollHeight: 500, clientHeight: 500 };
  it("hands a mostly-vertical swipe to the page when the grid can't scroll vertically", () => {
    assert.equal(guideWheelPageDelta({ deltaX: 6, deltaY: -300, ...flat }), -300);
    assert.equal(guideWheelPageDelta({ deltaX: -4, deltaY: 120, ...flat }), 120);
  });
  it("leaves sideways swipes to the grid", () => {
    assert.equal(guideWheelPageDelta({ deltaX: 200, deltaY: 40, ...flat }), 0);
    assert.equal(guideWheelPageDelta({ deltaX: 50, deltaY: 0, ...flat }), 0);
  });
  it("lets a vertically scrollable grid scroll until its edge", () => {
    const tall = { scrollHeight: 1500, clientHeight: 500 };
    assert.equal(guideWheelPageDelta({ deltaX: 0, deltaY: -100, scrollTop: 300, ...tall }), 0);
    assert.equal(guideWheelPageDelta({ deltaX: 0, deltaY: 100, scrollTop: 300, ...tall }), 0);
    assert.equal(guideWheelPageDelta({ deltaX: 0, deltaY: -100, scrollTop: 0, ...tall }), -100);
    assert.equal(guideWheelPageDelta({ deltaX: 0, deltaY: 100, scrollTop: 1000, ...tall }), 100);
  });
});
