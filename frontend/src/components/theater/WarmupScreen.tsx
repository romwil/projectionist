import { useEffect, useRef, useState, type CSSProperties, type RefObject } from "react";
import { getWarmupLines } from "../../api/client.js";
import ProjectorIllustration from "../brand/ProjectorIllustration";
import {
  LINE_HOLD_MS,
  WARMUP_STAGE,
  artFace,
  choicesDue,
  honestStatus,
  jokeForHumor,
  nextWarmupLine,
  warmupStageFit,
  type WarmupHumor,
  type WarmupLines,
} from "../../lib/warmupScreen.js";

export type WarmupScreenProps = {
  title?: string;
  year?: string;
  runtime?: string;
  /** Where it's starting; the web says "On this screen". */
  room?: string;
  posterUrl?: string;
  backdropUrl?: string;
  step?: string;
  reason?: string;
  /** Real progress, 0–1, when the engine reports it; otherwise the bar sweeps. */
  progress?: number | null;
  lines?: WarmupLines | null;
  humor?: WarmupHumor;
  elapsedMs?: number;
  hasPicture?: boolean;
  choicesHeld?: boolean;
  onKeepWaiting?: () => void;
  onTryAgain?: () => void;
  onBack?: () => void;
};

/** Shown with the choices when nothing more exact is known. */
const SLOW_START_MESSAGE = "This is taking longer than it should. Keep waiting, or try again.";

function useMedia(query: string) {
  const [matches, setMatches] = useState(() => {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    return window.matchMedia(query).matches;
  });
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return undefined;
    const list = window.matchMedia(query);
    const apply = () => setMatches(list.matches);
    apply();
    list.addEventListener?.("change", apply);
    return () => list.removeEventListener?.("change", apply);
  }, [query]);
  return matches;
}

/** The screen's size, for the 1920×1080 stage (wide) or the phone page (< 768 wide). */
function useBox(ref: RefObject<HTMLElement | null>) {
  const [box, setBox] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    const read = () => setBox({ width: node.clientWidth, height: node.clientHeight });
    read();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(read) : null;
    observer?.observe(node);
    window.addEventListener("resize", read);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", read);
    };
  }, [ref]);
  return box;
}

/**
 * The wait before the first frame, built to design/boards/warmup/warmup-1920
 * (design/specs/warmup.md): the title's art drifting under the board's
 * gradients, the title block, one warm-up line at a time, the honest status
 * under a thin progress line, and the cancel hint. Joke lines are decorative;
 * the status is the only thing a screen reader hears.
 */
export default function WarmupScreen({
  title = "",
  year = "",
  runtime = "",
  room = "",
  posterUrl = "",
  backdropUrl = "",
  step = "",
  reason = "",
  progress = null,
  lines = null,
  humor = "on",
  elapsedMs = 0,
  hasPicture = false,
  choicesHeld = false,
  onKeepWaiting,
  onTryAgain,
  onBack,
}: WarmupScreenProps) {
  const reduced = useMedia("(prefers-reduced-motion: reduce)");
  const touch = useMedia("(pointer: coarse)");
  const rootRef = useRef<HTMLElement | null>(null);
  const box = useBox(rootRef);
  const fit = warmupStageFit(box.width, box.height);
  const [fetched, setFetched] = useState<WarmupLines | null>(null);
  const lineDoc = lines || fetched;
  const choices = !choicesHeld && choicesDue({ elapsedMs, hasPicture });
  const usedRef = useRef(new Set<string>());
  const [line, setLine] = useState("");
  const [leaving, setLeaving] = useState("");
  const face = artFace(elapsedMs, reduced);
  useEffect(() => {
    if (lines) return undefined;
    let cancelled = false;
    getWarmupLines()
      .then((doc) => {
        if (!cancelled) setFetched(doc as WarmupLines);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [lines]);

  const joke = jokeForHumor(humor, line, choices);
  const status = honestStatus(step, elapsedMs);
  const meta = [year, runtime].filter(Boolean).join(" · ");
  const backdrop = backdropUrl || posterUrl;
  const poster = posterUrl || backdropUrl;
  const hasArt = Boolean(backdrop);

  // One line at a time, none repeating until all have shown; the old one fades as the next comes in.
  useEffect(() => {
    if (choices || humor !== "on" || line) return undefined;
    let text = nextWarmupLine(lineDoc, step, usedRef.current);
    if (!text && usedRef.current.size) {
      usedRef.current.clear();
      text = nextWarmupLine(lineDoc, step, usedRef.current);
    }
    if (!text) return undefined;
    usedRef.current.add(text);
    setLine(text);
    return undefined;
  }, [choices, humor, line, lineDoc, step]);

  useEffect(() => {
    if (choices || humor !== "on" || !line) return undefined;
    const timer = window.setTimeout(() => {
      setLeaving(reduced ? "" : line);
      setLine("");
    }, LINE_HOLD_MS);
    return () => window.clearTimeout(timer);
  }, [choices, humor, line, reduced]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") onBack?.();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onBack]);

  const pct =
    progress != null && Number.isFinite(progress) ? Math.min(1, Math.max(0, progress)) * 100 : null;
  const stageStyle: CSSProperties | undefined = fit.page
    ? undefined
    : {
        width: WARMUP_STAGE.width,
        height: WARMUP_STAGE.height,
        transform: `translate(${fit.x}px, ${fit.y}px) scale(${fit.scale || 0.0001})`,
        visibility: fit.scale ? undefined : "hidden",
      };

  return (
    <section
      ref={rootRef}
      className={`warmup-screen${reduced ? " warmup-screen--still" : ""}${fit.page ? " warmup-screen--page" : ""}`}
      data-testid="warmup-screen"
      data-step={step || "starting"}
      data-choices={choices ? "true" : "false"}
      data-humor={humor}
      data-layout={fit.page ? "page" : "stage"}
      onClick={(event) => {
        // "Tap to cancel" on touch screens: a tap anywhere but a button cancels.
        if (!touch || choices) return;
        if ((event.target as HTMLElement).closest("button")) return;
        onBack?.();
      }}
    >
      <div
        className="warmup-stage"
        style={stageStyle}
        data-scale={fit.page ? undefined : fit.scale.toFixed(4)}
      >
        <div className={`warmup-art${hasArt ? "" : " warmup-art--placeholder"}`} aria-hidden="true">
          {backdrop ? (
            <img
              className={`warmup-art-layer${face === "backdrop" ? " is-on" : ""}`}
              src={backdrop}
              alt=""
            />
          ) : null}
          {poster && poster !== backdrop ? (
            <img
              className={`warmup-art-layer warmup-art-layer--poster${face === "poster" ? " is-on" : ""}`}
              src={poster}
              alt=""
            />
          ) : null}
          <div className="warmup-tint" />
          <div className="warmup-scrim" />
          <ProjectorIllustration className="warmup-projector" width={420} />
          {humor !== "off" && !reduced ? <div className="warmup-beam" /> : null}
          <div className="warmup-grain" />
        </div>
        <div className="warmup-identity" aria-hidden="true">
          <p className="warmup-kicker">Now starting · {room || "On this screen"}</p>
          {title ? <h1 className="warmup-title">{title}</h1> : null}
          {meta ? <p className="warmup-meta">{meta}</p> : null}
        </div>
        <div className="warmup-joke-band" aria-hidden="true">
          {leaving && !choices ? (
            <p key={`out-${leaving}`} className="warmup-line warmup-line--leaving">
              {leaving}
            </p>
          ) : null}
          {joke ? (
            <p key={`in-${joke}`} className="warmup-line" data-testid="warmup-line">
              {joke}
            </p>
          ) : null}
        </div>
        {choices ? (
          <div className="warmup-choices" data-testid="warmup-choices">
            <p className="warmup-reason">{reason || SLOW_START_MESSAGE}</p>
            <div className="warmup-choice-row">
              <button type="button" onClick={onKeepWaiting}>
                Keep waiting
              </button>
              <button type="button" onClick={onTryAgain}>
                Try again
              </button>
              <button type="button" onClick={onBack}>
                Back
              </button>
            </div>
          </div>
        ) : null}
        <div className="warmup-progress">
          <div className="warmup-track" aria-hidden="true" data-testid="warmup-track">
            {pct == null ? (
              <span className="warmup-sweep" />
            ) : (
              <span className="warmup-fill" style={{ width: `${pct}%` }} />
            )}
          </div>
          <p className="warmup-status" role="status" aria-live="polite" data-testid="warmup-status">
            {status}
          </p>
        </div>
        <button type="button" className="warmup-cancel" onClick={onBack} data-testid="warmup-back">
          {touch ? "Tap to cancel" : "Press Esc to cancel"}
        </button>
      </div>
    </section>
  );
}
