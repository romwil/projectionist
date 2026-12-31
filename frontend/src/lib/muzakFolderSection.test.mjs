import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { readAllStyles } from "./readStyles.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const filler = readFileSync(join(here, "../pages/admin/LiveHouseholdSettings.tsx"), "utf8");
const weather = readFileSync(join(here, "../pages/admin/LiveChannelsSection.tsx"), "utf8");
const panel = readFileSync(join(here, "../components/admin/MuzakFolderPanel.tsx"), "utf8");
const styles = readAllStyles();

/** Source of the element that carries `data-testid`, including nested divs. */
function elementByTestId(source, testId) {
  const marker = `data-testid="${testId}"`;
  const at = source.indexOf(marker);
  assert.notEqual(at, -1, `missing ${testId}`);
  const open = source.lastIndexOf("<div", at);
  assert.notEqual(open, -1, `no opening div for ${testId}`);
  let depth = 0;
  for (let i = open; i < source.length; i += 1) {
    if (source.startsWith("<div", i)) {
      depth += 1;
    } else if (source.startsWith("</div>", i)) {
      depth -= 1;
      if (depth === 0) return source.slice(open, i + "</div>".length);
    }
  }
  throw new Error(`unclosed div for ${testId}`);
}

describe("Weather Channel music section", () => {
  it("lives on Weather Channel with narration, not on Filler & station IDs", () => {
    const fillerCard = elementByTestId(filler, "live-channels-filler-paths");
    assert.match(fillerCard, /live-channels-schedule-settings/);
    assert.match(fillerCard, /live-channels-filler-add/);
    assert.doesNotMatch(filler, /MuzakFolderPanel/);
    assert.doesNotMatch(filler, /live-muzak-folder/);
    assert.doesNotMatch(filler, /Weather Channel music/);
    assert.match(weather, /WeatherNarrationPanel/);
    const narrationAt = weather.indexOf("<WeatherNarrationPanel");
    const musicAt = weather.indexOf("<MuzakFolderPanel");
    assert.ok(narrationAt > 0, "Weather page should render narration");
    assert.ok(musicAt > narrationAt, "music panel should follow narration on Weather Channel");
  });

  it("uses its own service card and a single-column body, not the filler field grid", () => {
    assert.match(panel, /className="service-card live-channels-muzak-card"/);
    assert.match(panel, /className="service-card-header"[\s\S]*?<h3>Weather Channel music<\/h3>/);
    assert.match(panel, /data-testid="live-muzak-folder"/);
    assert.match(panel, /data-testid="live-muzak-path"/);
    assert.match(panel, /data-testid="live-muzak-shuffle"/);
    assert.match(panel, /Plays in random order/);
    assert.match(panel, /data-testid="live-muzak-clear"/);
    assert.match(panel, /data-testid="live-media-browser"/);
    assert.doesNotMatch(panel, /service-fields/);
    assert.match(
      styles,
      /\.live-channels-muzak-card\s*\{[^}]*margin-top:\s*var\(--space-4\)/s,
    );
    assert.match(
      styles,
      /\.muzak-folder-panel\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/s,
    );
    assert.doesNotMatch(styles, /\.muzak-folder-panel\s*\{[^}]*grid-column:\s*1\s*\/\s*-1/s);
  });
});
