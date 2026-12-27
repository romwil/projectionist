import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import PlayFromStart from "../PlayFromStart";
import TitleDetailLink from "../TitleDetailLink";
import { wakeOnPoint } from "../../lib/preparePlay";
import { formatResumeButtonLabel } from "../../lib/titleDetailNew";
import {
  formatHeroFactsLine,
  type ExploreHeroCandidate,
  type ExploreHeroMode,
  continuingCardFor,
} from "../../lib/exploreNew";
import {
  contrastInkForHex,
  normalizeCurator,
  splitReasonHighlight,
  type CuratorIdentity,
} from "../../lib/titleDetailNew";
import { libraryWatchTo, plexPlayRatingKey, titleDetailPath } from "../../lib/titleLinks.js";

export interface ExploreHeroNewProps {
  loading: boolean;
  mode: ExploreHeroMode;
  candidates: ExploreHeroCandidate[];
  curator?: Partial<CuratorIdentity> | null;
  /** What this member is partway through, so the hero can say Resume. */
  continuing?: Array<{ playRatingKey: string; item: Record<string, any> }>;
}

export default function ExploreHeroNew({
  loading,
  mode,
  candidates,
  curator,
  continuing = [],
}: ExploreHeroNewProps) {
  const location = useLocation();
  const [index, setIndex] = useState(0);
  const [announcement, setAnnouncement] = useState("");

  if (loading && candidates.length === 0) {
    return (
      <section
        className="ex-hero ex-hero-skeleton"
        aria-label="Loading tonight's pick"
        aria-busy="true"
        data-testid="ex-hero-skeleton"
      />
    );
  }

  if (candidates.length === 0) {
    const identity = normalizeCurator(curator);
    const monogramInk = contrastInkForHex(identity.accent);
    return (
      <section
        className="ex-hero ex-hero-empty"
        aria-label="Start here"
        data-testid="ex-hero-first-run"
      >
        <div className="ex-hero-media" aria-hidden="true">
          <div className="ex-hero-fallback" />
          <div className="ex-hero-veil" />
        </div>
        <div className="ex-hero-body">
          <div className="ex-hero-curator" data-testid="ex-hero-curator">
            <span
              className="ex-curator-monogram"
              style={{
                ["--ex-curator-accent" as string]: identity.accent,
                color: monogramInk,
              }}
              aria-hidden="true"
            >
              {identity.initial}
            </span>
            <span className="ex-hero-curator-text">
              <strong>{identity.name}</strong> · a good place to start
            </span>
          </div>
          <h2 className="ex-hero-title" data-testid="ex-hero-title">
            Start here
          </h2>
          <div className="ex-hero-actions">
            <Link to="/admin/connections" className="ex-btn-primary">
              Open Admin
            </Link>
          </div>
        </div>
      </section>
    );
  }

  const safeIndex = index % candidates.length;
  const active = candidates[safeIndex];
  const item = active.item;
  const identity = normalizeCurator(curator);
  const backdropUrl = String(item?.backdrop_url || item?.poster_url || "").trim();
  const pickKey = String(plexPlayRatingKey(item) || "").trim();
  const card = continuingCardFor(item, pickKey, continuing);
  const playKey = card?.playRatingKey || pickKey;
  const started = card?.item;
  const playTo = playKey ? libraryWatchTo(playKey, location) : null;
  const offsetMs = Number(started?.view_offset_ms || 0);
  const resumeLabel =
    offsetMs > 0
      ? formatResumeButtonLabel({
          offset_ms: offsetMs,
          remaining_ms: Number(started?.duration_ms || 0) - offsetMs,
        })
      : "";
  const detailPath = titleDetailPath(item as any);
  const facts = formatHeroFactsLine(item);
  const showReason = mode === "curated" && Boolean(active.reasonSentence);
  const reasonSegs = showReason
    ? splitReasonHighlight(active.reasonSentence, active.seedTitle)
    : [];

  function handlePickAnother() {
    if (candidates.length <= 1) return;
    const nextIdx = (safeIndex + 1) % candidates.length;
    setIndex(nextIdx);
    const nextTitle = String(candidates[nextIdx]?.item?.title || "another pick");
    setAnnouncement(`New pick: ${nextTitle}`);
  }

  return (
    <section
      className="ex-hero"
      aria-label={mode === "first-run" ? "Start here" : "Tonight's pick"}
      data-testid="ex-hero"
    >
      <div className="ex-hero-media" aria-hidden="true">
        {backdropUrl ? (
          <img
            className="ex-hero-backdrop"
            src={backdropUrl}
            alt=""
            decoding="async"
            loading="eager"
          />
        ) : (
          <div className="ex-hero-fallback" />
        )}
        <div className="ex-hero-veil" />
      </div>

      <div className="ex-hero-body">
        {/* Curator line */}
        <div className="ex-hero-curator" data-testid="ex-hero-curator">
          {mode !== "no-llm" ? (
            <>
              <span
                className="ex-curator-monogram"
                style={{
                  ["--ex-curator-accent" as string]: identity.accent,
                  color: contrastInkForHex(identity.accent),
                }}
                aria-hidden="true"
              >
                {identity.initial}
              </span>
              <span className="ex-hero-curator-text">
                <strong>{identity.name}</strong>
                <span aria-hidden="true"> · </span>
                <span>
                  {mode === "first-run" ? "a good place to start" : "my pick for tonight"}
                </span>
              </span>
            </>
          ) : (
            <span className="ex-hero-curator-text">Tonight&apos;s pick</span>
          )}
        </div>

        <h2
          className="ex-hero-title"
          data-testid="ex-hero-title"
          title={String(item?.title || "Untitled")}
        >
          {String(item?.title || "Untitled")}
        </h2>

        {facts ? (
          <p className="ex-hero-facts" data-testid="ex-hero-facts">
            {facts.split(" · ").map((part, idx) => {
              const isMono = /^(\d{4}|TMDB\s|4K|HDR|TV-|PG|R\b|G\b|NC-17|NR\b|S\d+\s*E\d+)/i.test(
                part.trim(),
              );
              return (
                <span key={`${idx}-${part}`}>
                  {idx > 0 ? " · " : ""}
                  <span className={isMono ? "ex-hero-fact-mono" : undefined}>{part}</span>
                </span>
              );
            })}
          </p>
        ) : null}

        {showReason ? (
          <p className="ex-hero-reason" data-testid="ex-hero-reason">
            {reasonSegs.map((seg, i) =>
              seg.isSeed ? (
                <span key={i} className="ex-seed-highlight">
                  {seg.text}
                </span>
              ) : (
                <span key={i}>{seg.text}</span>
              ),
            )}
          </p>
        ) : null}

        <div className="ex-hero-actions" data-testid="ex-hero-actions">
          {playTo ? (
            <div className="play-split">
              <Link
                to={playTo}
                {...wakeOnPoint(playKey)}
                className="ex-btn-primary"
                aria-label={`${resumeLabel ? "Resume" : "Play"} ${item?.title || "tonight's pick"}`}
                data-testid="ex-hero-play"
              >
                <span className="material-symbols-outlined ex-icon-md" aria-hidden="true">
                  play_arrow
                </span>
                <span>{resumeLabel || "Play"}</span>
              </Link>
              {resumeLabel ? (
                <PlayFromStart
                  to={libraryWatchTo(playKey, location, { startOver: true })}
                  className="ex-btn-primary"
                />
              ) : null}
            </div>
          ) : detailPath ? (
            <TitleDetailLink
              item={item as any}
              className="ex-btn-primary"
              data-testid="ex-hero-play"
            >
              <span className="material-symbols-outlined ex-icon-md" aria-hidden="true">
                play_arrow
              </span>
              <span>Open</span>
            </TitleDetailLink>
          ) : null}

          {detailPath ? (
            <TitleDetailLink
              item={item as any}
              className="ex-btn-ghost ex-hero-details-btn"
              data-testid="ex-hero-details"
            >
              Details
            </TitleDetailLink>
          ) : null}

          {candidates.length > 1 ? (
            <button
              type="button"
              className="ex-btn-ghost ex-hero-another-btn"
              onClick={handlePickAnother}
              data-testid="ex-hero-another"
            >
              <span className="material-symbols-outlined ex-icon-sm" aria-hidden="true">
                auto_awesome
              </span>
              <span className="ex-another-desktop">Pick another</span>
              <span className="ex-another-phone">Another</span>
            </button>
          ) : null}
        </div>

        <span className="sr-only" role="status" aria-live="polite" data-testid="ex-hero-live">
          {announcement}
        </span>
      </div>
    </section>
  );
}
