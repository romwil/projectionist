import test from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import { createElement } from "react";
import LiveTunerStrip from "../components/live/LiveTunerStrip";
import {
  formatLiveTunerCellText,
  hasLiveTunerStripData,
  liveTunerEpgLabel,
  liveTunerStripFromApi,
  tunerDotVariant,
} from "./liveTunerStrip";

test("LiveTunerStrip stays hidden when no antenna data is provided", () => {
  assert.equal(hasLiveTunerStripData(null), false);
  assert.equal(hasLiveTunerStripData(undefined), false);
  assert.equal(hasLiveTunerStripData({ tuners: [] }), false);

  assert.equal(renderToStaticMarkup(createElement(LiveTunerStrip)), "");
  assert.equal(
    renderToStaticMarkup(createElement(LiveTunerStrip, { data: { tuners: [] } })),
    "",
  );
});

test("LiveTunerStrip renders mono tuner cells and EPG summary when antenna data exists", () => {
  const html = renderToStaticMarkup(
    createElement(LiveTunerStrip, {
      data: {
        tuners: [
          {
            id: "tuner-1",
            label: "TUNER 1",
            state: "active",
            detail: "CH 04 · SNR 31 dB",
          },
          {
            id: "tuner-2",
            label: "TUNER 2",
            state: "busy",
            detail: "BUSY",
          },
          {
            id: "tuner-3",
            label: "TUNER 3",
            state: "idle",
            detail: "IDLE",
          },
        ],
        epg: { label: "EPG 48 h · updated 21:40", state: "ok" },
      },
    }),
  );

  assert.match(html, /data-testid="live-tuner-strip"/);
  assert.match(html, /TUNER 1 · CH 04 · SNR 31 dB/);
  assert.match(html, /TUNER 2 · BUSY/);
  assert.match(html, /TUNER 3 · IDLE/);
  assert.match(html, /EPG 48 h · updated 21:40/);
  assert.match(html, /live-tuner-dot is-ok/);
  assert.match(html, /live-tuner-dot is-warn/);
  assert.match(html, /live-tuner-dot is-idle/);
});

test("tunerDotVariant and formatLiveTunerCellText handle all states", () => {
  assert.equal(tunerDotVariant("active"), "ok");
  assert.equal(tunerDotVariant("busy"), "warn");
  assert.equal(tunerDotVariant("idle"), "idle");
  assert.equal(tunerDotVariant("error"), "err");
  assert.equal(
    formatLiveTunerCellText({ id: "1", label: "TUNER 1", state: "idle" }),
    "TUNER 1",
  );
});

test("server strip maps to the view model; unknown states read as idle", () => {
  const until = Date.UTC(2026, 11, 23, 12) / 1000;
  const data = liveTunerStripFromApi(
    {
      tuners: [
        { id: "t1", label: "HDHomeRun", state: "active", detail: "1 of 2 · 6.1" },
        { id: "t2", label: "Tvheadend", state: "weird" },
      ],
      epg: { until, without_guide: 2, state: "warn" },
    },
    "en-US",
  );
  assert.equal(data.tuners.length, 2);
  assert.equal(data.tuners[1].state, "idle");
  assert.equal(formatLiveTunerCellText(data.tuners[0]), "HDHomeRun · 1 of 2 · 6.1");
  assert.equal(data.epg.label, "Guide through Dec 23 · 2 channels without");
  assert.equal(data.epg.state, "warn");
});

test("no strip from the server hides the strip", () => {
  assert.equal(liveTunerStripFromApi(null), null);
  assert.equal(liveTunerStripFromApi({ tuners: [] }), null);
  assert.equal(liveTunerEpgLabel({ until: null, without_guide: 1 }), "No guide yet · 1 channel without");
});
