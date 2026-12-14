import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { readAllStyles } from "./readStyles.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const styles = readAllStyles();
const explorePage = readFileSync(join(here, "../pages/ExplorePage.tsx"), "utf8");

describe("explore and recommendations responsive layout", () => {
  it("contains explore page overflow and local poster-rail scrolling", () => {
    assert.match(styles, /\.explore-page\s*\{[^}]*overflow-x:\s*clip/s);
    assert.match(styles, /\.explore-card-rail\s*\{[^}]*max-width:\s*100%/s);
    assert.match(styles, /\.explore-card-rail\s*\{[^}]*overflow-x:\s*auto/s);
    assert.match(styles, /\.explore-motif-chips\s*\{[^}]*flex-wrap:\s*wrap/s);
    assert.match(styles, /\.explore-motif-chip\s*\{[^}]*max-width:\s*100%/s);
    assert.match(styles, /\.explore-section\s*\{[^}]*min-width:\s*0/s);
  });

  it("keeps Explore controls visible inside the reading column", () => {
    assert.match(styles, /\.explore-section-toolbar\s*\{[^}]*width:\s*min\(var\(--reading-column-max/s);
    assert.match(styles, /\.explore-section-toolbar\s*\{[^}]*overflow:\s*visible/s);
    assert.match(styles, /\.explore-section-bulk\s*\{[^}]*flex-wrap:\s*wrap/s);
    assert.match(styles, /\.media-browse-filter-menu\s+>\s+summary\s*\{[^}]*white-space:\s*nowrap/s);
  });

  it("keeps poster hover actions as corner icons on the poster", () => {
    assert.match(styles, /\.explore-poster\s*\{[^}]*position:\s*relative/s);
    assert.match(
      styles,
      /\.explore-hover-icon-watch\s*\{[^}]*top:\s*50%;[^}]*left:\s*50%;[^}]*transform:\s*translate\(-50%,\s*-50%\)/s,
    );
    assert.match(styles, /\.explore-hover-icon-trailer\s*\{[^}]*right:/s);
    assert.match(styles, /\.explore-hover-icon-recommend\s*\{[^}]*bottom:/s);
    assert.doesNotMatch(styles, /\.explore-card-hover-actions\s*\{[^}]*bottom:\s*3\.4rem/s);
  });

  it("makes the recommendations viewport fill width instead of a left-heavy column track", () => {
    assert.match(
      styles,
      /\.viewport \.turnstyle-track\s*\{[^}]*grid-template-columns:\s*repeat\(auto-fit/s,
    );
    assert.match(styles, /\.viewport \.turnstyle-track\s*\{[^}]*grid-auto-flow:\s*row/s);
    assert.match(styles, /\.viewport \.title-card\s*\{[^}]*min-width:\s*0/s);
    assert.match(styles, /\.viewport \.title-card \.overview\s*\{[^}]*-webkit-line-clamp:\s*4/s);
  });

  it("keeps inbox recommendation cards from collapsing into the 64px poster track", () => {
    assert.match(
      styles,
      /\.recommendation-card\s*\{[^}]*grid-template-columns:\s*64px\s+minmax\(0,\s*1fr\)/s,
    );
    assert.match(
      styles,
      /\.recommendation-card--text-only\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)/s,
    );
    assert.match(styles, /\.recommendation-card-body\s*\{[^}]*min-width:\s*0/s);
    assert.match(styles, /\.recommendations-inbox\s*\{[^}]*min-width:\s*0/s);
  });

  it("omits Live habits and Double Feature from Explore", () => {
    assert.doesNotMatch(explorePage, /WhatsOnTonightHabit/);
    assert.doesNotMatch(explorePage, /TonightDoubleFeatureHabit/);
    assert.doesNotMatch(explorePage, /liveWatchHref/);
    assert.doesNotMatch(explorePage, /anniversaryLiveStarter/);
    assert.doesNotMatch(styles, /\.tonight-double-feature\s*\{/);
  });

  it("loads Explore from the hub payload and surfaces episode arrivals", () => {
    assert.match(explorePage, /getExploreHub/);
    assert.match(explorePage, /getExploreFeedNewEpisodes/);
    assert.match(explorePage, /ExploreContinueRail/);
  });

  it("paints the Explore shell instead of a full-page loader while auth settles", () => {
    const appShell = readFileSync(join(here, "../layouts/AppShell.tsx"), "utf8");
    assert.doesNotMatch(explorePage, /blockUntilAuth=\{true\}|blockUntilAuth(?![=])/);
    assert.match(appShell, /blockUntilAuth && !authReady/);
    assert.match(appShell, /login-lede">Loading…/);
    // The viewport loader stays available for other shells. Explore must not use it.
    assert.doesNotMatch(
      explorePage.slice(explorePage.indexOf("function ExploreHome(")),
      /app-shell-auth-loading|login-lede">Loading…/,
    );
  });
});
