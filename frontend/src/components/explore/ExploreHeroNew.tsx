import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { Link, useLocation } from "react-router-dom";
import PlayFromStart from "../PlayFromStart";
import { Skeleton } from "../states";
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
import { getReducedMotionSnapshot, subscribeReducedMotion } from "../../lib/brandMotion";
import {
  formatProgrammeEyebrow,
  heroArtUrls,
  nextProgrammeIndex,
  prefersSaveData,
  prevProgrammeIndex,
  programmeDurationMs,
  roomLightFromAccent,
  sampleBackdropAccent,
  shouldAutoCycle,
  TOUCH_RESUME_MS,
} from "../../lib/exploreHeroMotion";

export interface ExploreHeroNewProps {
  loading: boolean;
  mode: ExploreHeroMode;
  candidates: ExploreHeroCandidate[];
  curator?: Partial<CuratorIdentity> | null;
  /** What this member is partway through, so the hero can say Resume. */
  continuing?: Array<{ playRatingKey: string; item: Record<string, any> }>;
}

function menuOverHero(): boolean {
  if (typeof document === "undefined") return false;
  return Boolean(
    document.querySelector(
      '[data-testid="title-detail-drawer"], [data-testid="curator-panel"], [role="dialog"], [aria-modal="true"]',
    ),
  );
}

function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribeReducedMotion, getReducedMotionSnapshot, () => false);
}

function HeroArt({
  slot,
  candidate,
  active,
  reducedMotion,
  saveData,
  durationMs,
  onReady,
  onSample,
}: {
  slot: number;
  candidate: ExploreHeroCandidate;
  active: boolean;
  reducedMotion: boolean;
  saveData: boolean;
  durationMs: number;
  onReady: (slot: number) => void;
  onSample: (image: HTMLImageElement) => void;
}) {
  const { backdrop, poster } = heroArtUrls(candidate);
  const [failedBackdrop, setFailedBackdrop] = useState(false);
  const [failedPoster, setFailedPoster] = useState(false);
  const src = !failedBackdrop && backdrop ? backdrop : !failedPoster && poster ? poster : "";
  const blurred = Boolean(src && src === poster && (!backdrop || failedBackdrop));
  const imgRef = useRef<HTMLImageElement | null>(null);
  const reported = useRef("");

  const reportReady = useCallback(
    (node?: HTMLImageElement | null) => {
      if (reported.current === src) return;
      reported.current = src;
      onReady(slot);
      if (active && node) onSample(node);
    },
    [active, onReady, onSample, slot, src],
  );

  useEffect(() => {
    if (!src) {
      reportReady(null);
      return;
    }
    const node = imgRef.current;
    if (node?.complete && node.naturalWidth > 0) reportReady(node);
  }, [reportReady, src]);

  return (
    <div
      className={`ex-hero-layer${active ? " is-active" : ""}${reducedMotion ? " is-still" : ""}${
        saveData ? " is-calm" : ""
      }`}
      style={{ ["--ex-hero-hold" as string]: `${durationMs}ms` }}
      aria-hidden="true"
    >
      {src ? (
        <img
          ref={imgRef}
          className={`ex-hero-backdrop${blurred ? " is-blurred" : ""}`}
          src={src}
          alt=""
          decoding="async"
          loading="eager"
          onLoad={(event) => reportReady(event.currentTarget)}
          onError={() => {
            if (src === backdrop && poster && poster !== backdrop) setFailedBackdrop(true);
            else if (src === poster) setFailedPoster(true);
            else setFailedBackdrop(true);
            reportReady(null);
          }}
        />
      ) : (
        <div className="ex-hero-fallback" />
      )}
    </div>
  );
}

export default function ExploreHeroNew({
  loading,
  mode,
  candidates,
  curator,
  continuing = [],
}: ExploreHeroNewProps) {
  const location = useLocation();
  const reducedMotion = useReducedMotion();
  const saveData = prefersSaveData();
  const durationMs = programmeDurationMs(saveData);
  const [index, setIndex] = useState(0);
  const [outgoing, setOutgoing] = useState<number | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [liveMode, setLiveMode] = useState<"off" | "polite">("off");
  const [hoverPaused, setHoverPaused] = useState(false);
  const [focusPaused, setFocusPaused] = useState(false);
  const [visitPaused, setVisitPaused] = useState(false);
  const [touchPaused, setTouchPaused] = useState(false);
  const [hidden, setHidden] = useState(
    () =>
      typeof document !== "undefined" &&
      (document.hidden || document.visibilityState === "hidden"),
  );
  const [menuPaused, setMenuPaused] = useState(false);
  const [loaded, setLoaded] = useState<Set<number>>(() => new Set());
  const [glow, setGlow] = useState<{ a: string; b: string; showA: boolean }>({
    a: "",
    b: "",
    showA: true,
  });
  const heroRef = useRef<HTMLElement | null>(null);
  const touchTimer = useRef<number | null>(null);
  const swipeStart = useRef<{ x: number; y: number } | null>(null);
  const cycleTimer = useRef<number | null>(null);
  const [copyEpoch, setCopyEpoch] = useState(0);
  const loadedRef = useRef(loaded);

  const count = candidates.length;
  const candidateStamp = candidates
    .map((entry) => String(entry.item?.rating_key || entry.item?.title || ""))
    .join("|");
  const [seenStamp, setSeenStamp] = useState(candidateStamp);
  if (candidateStamp !== seenStamp) {
    setSeenStamp(candidateStamp);
    setIndex(0);
    setOutgoing(null);
    setLoaded(new Set());
  }
  const safeIndex = count ? index % count : 0;
  const active = candidates[safeIndex];
  const many = count > 1;

  const paused = hoverPaused || focusPaused || visitPaused || touchPaused || menuPaused || hidden;
  const cycling = shouldAutoCycle({ count, paused, reducedMotion, hidden });

  const markLoaded = useCallback((slot: number) => {
    setLoaded((prev) => {
      if (prev.has(slot)) return prev;
      const next = new Set(prev);
      next.add(slot);
      return next;
    });
  }, []);

  const applyGlow = useCallback((color: string) => {
    setGlow((prev) => {
      const shown = prev.showA ? prev.a : prev.b;
      if (shown === color) return prev;
      if (prev.showA) return { a: prev.a, b: color, showA: false };
      return { a: color, b: prev.b, showA: true };
    });
  }, []);

  const sampleFromImage = useCallback(
    (candidate: ExploreHeroCandidate | undefined, image?: HTMLImageElement | null) => {
      if (reducedMotion) return;
      const stored = roomLightFromAccent(candidate?.accent);
      if (stored) {
        applyGlow(stored);
        return;
      }
      if (image) {
        const sampled = sampleBackdropAccent(image);
        applyGlow(sampled);
        return;
      }
      applyGlow("");
    },
    [applyGlow, reducedMotion],
  );

  const goTo = useCallback(
    (nextIdx: number, announce: boolean) => {
      if (!count) return;
      const wrapped = ((nextIdx % count) + count) % count;
      setOutgoing(safeIndex);
      setIndex(wrapped);
      setCopyEpoch((value) => value + 1);
      if (announce) {
        const title = String(candidates[wrapped]?.item?.title || "another pick");
        setLiveMode("polite");
        setAnnouncement(`Tonight's programme: ${title}`);
      } else {
        setLiveMode("off");
      }
    },
    [candidates, count, safeIndex],
  );

  const step = useCallback(
    (dir: -1 | 1, announce: boolean) => {
      if (!many) return;
      const ready = loadedRef.current;
      const nextIdx =
        dir === 1
          ? nextProgrammeIndex(safeIndex, count, ready.size ? ready : null)
          : prevProgrammeIndex(safeIndex, count);
      goTo(nextIdx, announce);
    },
    [count, goTo, many, safeIndex],
  );

  useEffect(() => {
    loadedRef.current = loaded;
  }, [loaded]);

  useEffect(() => {
    if (typeof document === "undefined") return undefined;
    const onVis = () => setHidden(document.hidden || document.visibilityState === "hidden");
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  useEffect(() => {
    if (typeof document === "undefined") return undefined;
    const syncMenu = () => setMenuPaused(menuOverHero());
    syncMenu();
    const observer = new MutationObserver(syncMenu);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["aria-modal", "role"],
    });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!cycling) {
      if (cycleTimer.current != null) window.clearTimeout(cycleTimer.current);
      cycleTimer.current = null;
      return undefined;
    }
    cycleTimer.current = window.setTimeout(() => {
      if (typeof document !== "undefined" && (document.hidden || document.visibilityState === "hidden")) {
        return;
      }
      const ready = loadedRef.current;
      const nextIdx = nextProgrammeIndex(safeIndex, count, ready.size ? ready : null);
      goTo(nextIdx, false);
    }, durationMs);
    return () => {
      if (cycleTimer.current != null) window.clearTimeout(cycleTimer.current);
    };
  }, [cycling, durationMs, goTo, count, safeIndex]);

  useEffect(() => {
    const next = candidates[nextProgrammeIndex(safeIndex, count)];
    const { backdrop, poster } = next ? heroArtUrls(next) : { backdrop: "", poster: "" };
    const url = backdrop || poster;
    if (!url || typeof Image === "undefined") return undefined;
    const img = new Image();
    img.decoding = "async";
    img.src = url;
    const slot = nextProgrammeIndex(safeIndex, count);
    img.onload = () => markLoaded(slot);
    return undefined;
  }, [candidates, count, markLoaded, safeIndex]);

  useEffect(() => {
    return () => {
      if (touchTimer.current != null) window.clearTimeout(touchTimer.current);
    };
  }, []);

  useEffect(() => {
    const node = heroRef.current;
    if (!node || !many) return undefined;
    const onEnter = () => setHoverPaused(true);
    const onLeave = () => setHoverPaused(false);
    const onFocusIn = () => setFocusPaused(true);
    const onFocusOut = (event: FocusEvent) => {
      if (!node.contains(event.relatedTarget as Node | null)) setFocusPaused(false);
    };
    const onPointerDown = (event: PointerEvent) => {
      if (event.pointerType !== "touch") return;
      setTouchPaused(true);
      if (touchTimer.current != null) window.clearTimeout(touchTimer.current);
      touchTimer.current = window.setTimeout(() => setTouchPaused(false), TOUCH_RESUME_MS);
      swipeStart.current = { x: event.clientX, y: event.clientY };
    };
    const onPointerUp = (event: PointerEvent) => {
      const start = swipeStart.current;
      swipeStart.current = null;
      if (!start) return;
      const dx = event.clientX - start.x;
      const dy = event.clientY - start.y;
      if (Math.abs(dx) < 40 || Math.abs(dx) < Math.abs(dy)) return;
      step(dx < 0 ? 1 : -1, true);
    };
    const onKey = (event: KeyboardEvent) => {
      if (!node.contains(document.activeElement)) return;
      if (event.key === "ArrowRight") {
        event.preventDefault();
        step(1, true);
      } else if (event.key === "ArrowLeft") {
        event.preventDefault();
        step(-1, true);
      }
    };
    node.addEventListener("mouseenter", onEnter);
    node.addEventListener("mouseleave", onLeave);
    node.addEventListener("focusin", onFocusIn);
    node.addEventListener("focusout", onFocusOut);
    node.addEventListener("pointerdown", onPointerDown);
    node.addEventListener("pointerup", onPointerUp);
    node.addEventListener("keydown", onKey);
    return () => {
      node.removeEventListener("mouseenter", onEnter);
      node.removeEventListener("mouseleave", onLeave);
      node.removeEventListener("focusin", onFocusIn);
      node.removeEventListener("focusout", onFocusOut);
      node.removeEventListener("pointerdown", onPointerDown);
      node.removeEventListener("pointerup", onPointerUp);
      node.removeEventListener("keydown", onKey);
    };
  }, [many, step]);

  const item = active?.item;
  const identity = normalizeCurator(curator);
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
  const showReason = mode === "curated" && Boolean(active?.reasonSentence);
  const reasonSegs = showReason
    ? splitReasonHighlight(active.reasonSentence, active.seedTitle)
    : [];
  const eyebrow = formatProgrammeEyebrow(safeIndex, count);
  const stillClass = reducedMotion ? " is-still" : "";

  const layers = useMemo(() => {
    const slots = new Set<number>([safeIndex]);
    if (outgoing != null) slots.add(outgoing);
    return [...slots];
  }, [outgoing, safeIndex]);

  if (loading && candidates.length === 0) {
    return (
      <section
        className="ex-hero ex-hero-skeleton"
        aria-label="Loading tonight's pick"
        aria-busy="true"
        data-testid="ex-hero-skeleton"
      >
        <Skeleton kind="hero" delayMs={0} testId="ex-hero-skeleton-kit" label="Loading tonight's pick" />
      </section>
    );
  }

  if (candidates.length === 0) {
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

  return (
    <section
      ref={heroRef}
      className={`ex-hero${stillClass}${saveData ? " is-calm" : ""}${visitPaused ? " is-paused" : ""}`}
      aria-label={mode === "first-run" ? "Start here" : "Tonight's programme"}
      aria-roledescription="carousel"
      data-testid="ex-hero"
    >
      <div className="ex-room-glow" aria-hidden="true">
        <span
          className={`ex-room-glow-layer${glow.showA ? " is-on" : ""}`}
          style={{ ["--ex-room-light" as string]: glow.a || "var(--pj-accent)" }}
        />
        <span
          className={`ex-room-glow-layer${!glow.showA ? " is-on" : ""}`}
          style={{ ["--ex-room-light" as string]: glow.b || "var(--pj-accent)" }}
        />
      </div>

      <div className="ex-hero-media" aria-hidden="true">
        {layers.map((slot) => (
          <HeroArt
            key={`${slot}-${heroArtUrls(candidates[slot]).backdrop}-${heroArtUrls(candidates[slot]).poster}`}
            slot={slot}
            candidate={candidates[slot]}
            active={slot === safeIndex}
            reducedMotion={reducedMotion}
            saveData={saveData}
            durationMs={durationMs}
            onReady={markLoaded}
            onSample={(image) => sampleFromImage(candidates[slot], image)}
          />
        ))}
        <div className="ex-hero-veil" />
      </div>

      {many ? (
        <div className="ex-hero-controls" data-testid="ex-hero-controls">
          <button
            type="button"
            className="ex-hero-ctrl"
            aria-label="Previous pick"
            data-testid="ex-hero-prev"
            onClick={() => step(-1, true)}
          >
            ‹
          </button>
          <button
            type="button"
            className="ex-hero-ctrl"
            aria-label={visitPaused ? "Resume tonight's programme" : "Pause tonight's programme"}
            aria-pressed={visitPaused}
            data-testid="ex-hero-pause"
            onClick={() => setVisitPaused((value) => !value)}
          >
            {visitPaused ? "▶" : "❙❙"}
          </button>
          <button
            type="button"
            className="ex-hero-ctrl"
            aria-label="Next pick"
            data-testid="ex-hero-next"
            onClick={() => step(1, true)}
          >
            ›
          </button>
        </div>
      ) : null}

      <div className={`ex-hero-body${stillClass}`} key={copyEpoch}>
        <p className="ex-hero-programme" data-testid="ex-hero-programme">
          {eyebrow}
        </p>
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

          {many ? (
            <button
              type="button"
              className="ex-btn-ghost ex-hero-phone-pause"
              aria-label={visitPaused ? "Resume tonight's programme" : "Pause tonight's programme"}
              aria-pressed={visitPaused}
              data-testid="ex-hero-phone-pause"
              onClick={() => setVisitPaused((value) => !value)}
            >
              {visitPaused ? "Resume" : "Pause"}
            </button>
          ) : null}
        </div>

        {many ? (
          <div
            className="ex-hero-dots"
            role="tablist"
            aria-label="Tonight's picks"
            data-testid="ex-hero-dots"
          >
            {candidates.map((candidate, slot) => (
              <button
                key={`dot-${slot}`}
                type="button"
                role="tab"
                aria-selected={slot === safeIndex}
                aria-label={`Show ${candidate.item?.title || `pick ${slot + 1}`}`}
                className={`ex-hero-dot${slot === safeIndex ? " is-current" : ""}`}
                onClick={() => goTo(slot, true)}
              />
            ))}
          </div>
        ) : null}

        <span className="sr-only" role="status" aria-live={liveMode} data-testid="ex-hero-live">
          {announcement}
        </span>
      </div>

      {many ? (
        <div className="ex-hero-strip" data-testid="ex-hero-strip">
          <p className="ex-hero-strip-label">Tonight</p>
          <div className="ex-hero-strip-track">
            {candidates.map((candidate, slot) => {
              const art = heroArtUrls(candidate);
              const thumb = art.backdrop || art.poster;
              return (
                <button
                  key={`strip-${slot}`}
                  type="button"
                  className={`ex-hero-thumb${slot === safeIndex ? " is-current" : ""}`}
                  aria-label={`Show ${candidate.item?.title || `pick ${slot + 1}`}`}
                  aria-current={slot === safeIndex ? "true" : undefined}
                  data-testid={`ex-hero-thumb-${slot}`}
                  onClick={() => goTo(slot, true)}
                >
                  {thumb ? <img src={thumb} alt="" /> : <span className="ex-hero-thumb-fallback" />}
                </button>
              );
            })}
          </div>
          {reducedMotion ? null : (
            <div className="ex-hero-segments" aria-hidden="true" data-testid="ex-hero-segments">
              {candidates.map((_, slot) => (
                <span
                  key={`seg-${slot}`}
                  className={`ex-hero-segment${slot === safeIndex ? " is-current" : ""}${
                    slot < safeIndex ? " is-done" : ""
                  }`}
                >
                  <span
                    className="ex-hero-segment-fill"
                    style={{ ["--ex-hero-hold" as string]: `${durationMs}ms` }}
                  />
                </span>
              ))}
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}
