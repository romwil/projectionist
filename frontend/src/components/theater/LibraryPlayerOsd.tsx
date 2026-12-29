import { Fragment, useEffect, useRef, useState } from "react";
import type {
  ChangeEvent,
  KeyboardEvent,
  PointerEvent as ReactPointerEvent,
  ReactNode,
} from "react";

import { POP_OUT_OF_WINDOW_LABEL } from "../../lib/inAppPip.js";
import { formatClockMs, SCRUB_MAX } from "../../lib/theaterPlayer.js";
import { playFrameMenuLabel } from "../../lib/uiPrefs.js";
import {
  formatSubtitleDelay,
  formatSubtitleSource,
  SUBTITLE_DELAY_STEP_SEC,
  SUBTITLE_PREPARING_NOTE,
} from "../../lib/subtitleCues.js";
import {
  groupSubtitleResults,
  releaseNameParts,
  SUBTITLE_SEARCH_IDLE,
  SUBTITLE_SEARCHING,
  subtitleResultNote,
} from "../../lib/subtitleSearch";
import type { SubtitleSearchState } from "../../lib/subtitleSearch";
import { useHoldRepeatDelay } from "./useHoldRepeatDelay";
import {
  formatRemainingMs,
  hoverTimeMs,
  PLAYBACK_SPEEDS,
  speedLabel,
  WATCH_SKIP_SECONDS,
} from "../../lib/watchNew";
import type { CuratorPanelContext } from "../../lib/curatorPanel";
import type { SubtitleStyle, WatchTitleBlock } from "../../lib/watchNew";
import { SUBTITLE_BACKGROUNDS, SUBTITLE_COLORS } from "../../lib/watchNew";
import type { PlaybackQualityMetadata, SubtitleSearchResult } from "../../api/types";
import { formatAudioTrackLabel } from "../../lib/audioTracks";
import { originalQualityMeta } from "../../lib/qualityMenu";
import type { AudioTrack } from "../../lib/audioTracks";
import { clampTooltipLeftPct } from "../../lib/trickplay";
import type { TrickplayPreview } from "../../lib/trickplay";
import type { SubtitleTrack } from "./SubtitlePicker";
import WatchCuratorPanel from "./WatchCuratorPanel";

export type WatchOsdPanel = "" | "subs" | "settings" | "more" | "curator" | "info" | "title";

export type LibraryPlayerOsdProps = {
  title: WatchTitleBlock;
  popout?: boolean;
  phone?: boolean;
  nowMs: number;
  durationMs: number;
  bufferedPct: number;
  sliderPct: number;
  playing: boolean;
  panel: WatchOsdPanel;
  onPanel: (panel: WatchOsdPanel) => void;
  curatorSheet?: boolean;
  curatorContext?: CuratorPanelContext | null;
  llmConfigured?: boolean;
  onNavigateHref?: (href: string) => void;
  volume: number;
  muted: boolean;
  onVolume: (value: number) => void;
  onToggleMute: () => void;
  speed: number;
  onSpeed: (rate: number) => void;
  fullscreen: boolean;
  pipSupported?: boolean;
  pipActive?: boolean;
  shrinkOntoPage?: boolean;
  popOutOfWindow?: boolean;
  plexHref?: string;
  blackFrame?: boolean;
  nextLabel?: string;
  showNextPill?: boolean;
  onNext?: () => void;
  onTitleDetails?: () => void;
  /** Title details, shown under the controls while that panel is open. */
  titleInfo?: ReactNode;
  onMarkWatched?: () => void;
  markedWatched?: boolean;
  onReport?: () => void;
  /** Owner only: opens Media info. */
  onMediaInfo?: () => void;
  audioTracks?: AudioTrack[];
  activeAudioId?: string;
  audioPreparingId?: string;
  audioError?: string;
  onSelectAudio?: (track: AudioTrack) => void;
  subTracks: SubtitleTrack[];
  burnInTracks: SubtitleTrack[];
  activeSub: number | string;
  subsState?: string;
  subsError?: string;
  subListNote?: string;
  subDelay: number;
  activeBurnIn?: boolean;
  subStyle: SubtitleStyle;
  onSubStyle: (style: Partial<SubtitleStyle>) => void;
  onFindMore?: () => void;
  subSearch?: SubtitleSearchState;
  onChooseFound?: (result: SubtitleSearchResult) => void;
  onSkipBy: (seconds: number) => void;
  onTogglePlayback: () => void;
  onBeginScrub?: () => void;
  onEndScrub?: () => void;
  onScrubInput?: (event: ChangeEvent<HTMLInputElement>) => void;
  onFullscreen: () => void;
  onPictureInPicture: () => void;
  onLeaveWatch: () => void;
  onOpenPopout?: () => void;
  onToggleBlackFrame?: () => void;
  onSelectSubtitle: (track: Pick<SubtitleTrack, "index"> | SubtitleTrack) => void;
  onDelayChange?: (value: number) => void;
  trickplayPreview?: (timeMs: number) => TrickplayPreview | null;
  quality?: PlaybackQualityMetadata | null;
  autoQuality?: boolean;
  qualitySwitching?: boolean;
  qualityError?: string;
  onSelectQuality?: (qualityId: string) => void;
  onSelectAutoQuality?: () => void;
};

function Icon({ name }: { name: string }) {
  return (
    <span className="material-symbols-outlined" aria-hidden="true">
      {name}
    </span>
  );
}

/** Space and Enter press the focused row; the player would pause on Space. */
function keepPressKeys(event: KeyboardEvent) {
  if (event.key === " " || event.key === "Enter") event.stopPropagation();
}

/**
 * Watch controls (design/specs/watch.md). Renders inside the theater
 * OSD host, so show/hide and the 3 s idle timer stay with `TheaterPlayer`.
 */
export default function LibraryPlayerOsd(props: LibraryPlayerOsdProps) {
  const {
    title,
    popout,
    phone,
    nowMs,
    durationMs,
    bufferedPct,
    sliderPct,
    playing,
    panel,
    onPanel,
    curatorSheet,
    curatorContext,
    llmConfigured = true,
    onNavigateHref,
    volume,
    muted,
    onVolume,
    onToggleMute,
    speed,
    onSpeed,
    fullscreen,
    pipSupported,
    pipActive = false,
    shrinkOntoPage,
    popOutOfWindow,
    plexHref,
    blackFrame,
    nextLabel,
    showNextPill,
    onNext,
    onTitleDetails,
    titleInfo,
    onMarkWatched,
    markedWatched,
    onReport,
    onMediaInfo,
    audioTracks = [],
    activeAudioId = "",
    audioPreparingId = "",
    audioError = "",
    onSelectAudio,
    subTracks,
    burnInTracks,
    activeSub,
    subsState,
    subsError,
    subListNote,
    subDelay,
    activeBurnIn,
    subStyle,
    onSubStyle,
    onFindMore,
    subSearch = SUBTITLE_SEARCH_IDLE,
    onChooseFound,
    onSkipBy,
    onTogglePlayback,
    onBeginScrub,
    onEndScrub,
    onScrubInput,
    onFullscreen,
    onPictureInPicture,
    onLeaveWatch,
    onOpenPopout,
    onToggleBlackFrame,
    onSelectSubtitle,
    onDelayChange,
    trickplayPreview,
    quality,
    autoQuality = false,
    qualitySwitching = false,
    qualityError = "",
    onSelectQuality,
    onSelectAutoQuality,
  } = props;
  const trackRef = useRef<HTMLLabelElement | null>(null);
  const [hover, setHover] = useState<{ ms: number; pct: number; width: number } | null>(null);
  const subsOn = activeSub !== -1;
  const stepperActive = panel === "subs" && subsOn && !activeBurnIn && Boolean(onDelayChange);
  const { bindStepButton, stopHold } = useHoldRepeatDelay(subDelay, onDelayChange, stepperActive);
  const finding = subSearch.state === "loading";
  const foundGroups = groupSubtitleResults(subSearch.results);
  const foundRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    // The list opens below the button, which is often the last thing in view on a phone.
    if (subSearch.state === "ready") foundRef.current?.scrollIntoView({ block: "nearest" });
  }, [subSearch.state]);
  const pickable = subTracks.filter((track) => track.renderable !== false && !track.burnIn);
  const playedPct = Math.max(0, Math.min(100, (sliderPct / SCRUB_MAX) * 100));
  const toggle = (next: WatchOsdPanel) => onPanel(panel === next ? "" : next);
  const showPip = pipSupported || shrinkOntoPage;

  function onTrackMove(event: ReactPointerEvent<HTMLLabelElement>) {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || !durationMs) return;
    const ms = hoverTimeMs(event.clientX, rect.left, rect.width, durationMs);
    setHover({ ms, pct: (ms / durationMs) * 100, width: rect.width });
  }

  const hoverPreview = hover && trickplayPreview ? trickplayPreview(hover.ms) : null;
  const hoverCue = hoverPreview?.ready ? hoverPreview.cue : null;
  const tipLeftPct = hover
    ? clampTooltipLeftPct(hover.pct, hover.width, hoverCue ? 204 : 64)
    : 0;

  return (
    <div
      className={`pl-osd${phone ? " pl-osd--phone" : ""}${panel === "subs" ? " pl-osd--panel" : ""}${panel === "curator" ? " pl-osd--curator" : ""}`}
      data-testid="library-osd-inner"
    >
      {panel === "curator" ? (
        <div
          className={`pl-curator-dim${curatorSheet ? " pl-curator-dim--sheet" : ""}`}
          data-testid="pl-curator-dim"
          aria-hidden="true"
          onClick={curatorSheet ? () => onPanel("") : undefined}
        />
      ) : null}
      <div className="pl-top" data-theater-chrome="true">
        <button
          type="button"
          className="pl-glass"
          onClick={onLeaveWatch}
          aria-label="Back"
          data-testid="library-close"
        >
          <Icon name="arrow_back" />
        </button>
        <div className="pl-titleblock">
          {popout ? <p className="pl-kicker">Pop-out</p> : null}
          {title.kicker ? (
            <p className="pl-kicker" data-testid="pl-kicker">
              {title.kicker}
            </p>
          ) : null}
          <h2 className="pl-title" data-testid="pl-title">
            {title.title}
            {title.year ? <span className="pl-year"> ({title.year})</span> : null}
          </h2>
          {title.meta ? <p className="pl-meta">{title.meta}</p> : null}
        </div>
        {panel === "subs" || panel === "curator" ? null : (
          <div className="pl-top-actions">
            <button
              type="button"
              className="pl-glass"
              onClick={() => toggle("curator")}
              aria-label="Ask the curator"
              aria-expanded={false}
              title="Ask the curator"
              data-testid="pl-ask-curator"
            >
              <Icon name="auto_awesome" />
            </button>
            <div className="pl-menu-wrap">
              <button
                type="button"
                className={`pl-glass${panel === "more" ? " is-active" : ""}`}
                onClick={() => toggle("more")}
                aria-label="More"
                aria-expanded={panel === "more"}
                aria-haspopup="menu"
                data-testid="library-osd-more"
              >
                <Icon name="more_horiz" />
              </button>
              {panel === "more" ? (
                <div className="pl-menu pl-menu--down" role="menu" data-testid="library-osd-menu">
                  {onTitleDetails ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={onTitleDetails}
                      data-testid="pl-title-details"
                    >
                      Title details
                    </button>
                  ) : null}
                  {onMarkWatched ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={onMarkWatched}
                      disabled={markedWatched}
                      data-testid="pl-mark-watched"
                    >
                      {markedWatched ? "Marked watched" : "Mark watched"}
                    </button>
                  ) : null}
                  {onMediaInfo ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={onMediaInfo}
                      data-testid="pl-media-info-open"
                    >
                      Media info
                    </button>
                  ) : null}
                  {onReport ? (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={onReport}
                      data-testid="pl-report"
                    >
                      Report a problem
                    </button>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        )}
      </div>

      {panel === "curator" ? (
        <WatchCuratorPanel
          context={curatorContext ?? null}
          nowMs={nowMs}
          isSheet={Boolean(curatorSheet)}
          llmConfigured={llmConfigured}
          onClose={() => onPanel("")}
          onNavigate={onNavigateHref}
        />
      ) : null}

      {panel === "subs" ? (
        <section
          className="pl-panel"
          aria-label="Audio & subtitles"
          data-theater-chrome="true"
          data-testid="library-cc-picker"
        >
          <header className="pl-panel-head">
            <h3>Audio &amp; subtitles</h3>
            <button
              type="button"
              className="pl-icon-btn"
              onClick={() => onPanel("")}
              aria-label="Close"
              data-testid="pl-subs-close"
            >
              <Icon name="close" />
            </button>
          </header>
          {audioTracks.length > 0 ? (
            <>
              <p className="pl-panel-label">Audio</p>
              <div
                className="pl-rows"
                role="radiogroup"
                aria-label="Audio"
                data-testid="library-audio-picker"
              >
                {audioTracks.map((track) => {
                  const selected = activeAudioId ? activeAudioId === track.id : Boolean(track.selected);
                  const preparing = audioPreparingId === track.id || track.status === "preparing";
                  return (
                    <button
                      key={track.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      aria-busy={preparing || undefined}
                      disabled={Boolean(audioPreparingId)}
                      className={`pl-row${selected ? " is-selected" : ""}${preparing ? " is-preparing" : ""}`}
                      onClick={() => onSelectAudio?.(track)}
                      data-testid="library-audio-track"
                      data-track-id={track.id}
                    >
                      <span className="pl-row-check">{selected ? <Icon name="check" /> : null}</span>
                      <span className="pl-row-label">{formatAudioTrackLabel(track)}</span>
                      {preparing ? (
                        <span className="pl-row-source" data-testid="library-audio-preparing">
                          Preparing audio…
                        </span>
                      ) : track.default ? (
                        <span className="pl-row-source" data-testid="library-audio-default">
                          Default
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
              {audioPreparingId ? (
                <p className="pl-note" role="status" aria-live="polite" data-testid="library-audio-status">
                  Preparing audio…
                </p>
              ) : null}
              {audioError ? (
                <p className="pl-note pl-note--error" role="alert" data-testid="library-audio-error">
                  {audioError}
                </p>
              ) : null}
            </>
          ) : null}
          <p className="pl-panel-label">Subtitles</p>
          <div className="pl-rows" role="radiogroup" aria-label="Subtitles">
            <button
              type="button"
              role="radio"
              aria-checked={!subsOn}
              className={`pl-row${!subsOn ? " is-selected" : ""}`}
              onClick={() => onSelectSubtitle({ index: -1 })}
              data-testid="library-cc-picker-off"
            >
              <span className="pl-row-check">{!subsOn ? <Icon name="check" /> : null}</span>
              <span className="pl-row-label">Off</span>
            </button>
            {pickable.map((track) => {
              const provenance = formatSubtitleSource(track);
              return (
                <button
                  key={track.index}
                  type="button"
                  role="radio"
                  aria-checked={activeSub === track.index}
                  className={`pl-row${activeSub === track.index ? " is-selected" : ""}`}
                  onClick={() => onSelectSubtitle(track)}
                  data-testid="library-cc-picker-track"
                >
                  <span className="pl-row-check">
                    {activeSub === track.index ? <Icon name="check" /> : null}
                  </span>
                  <span className="pl-row-label">{track.label}</span>
                  {provenance.label || provenance.fpsNote ? (
                    <span
                      className="pl-row-source"
                      title={provenance.title || undefined}
                      data-testid="pl-row-source"
                    >
                      {provenance.label ? <span>{provenance.label}</span> : null}
                      {provenance.fpsNote ? (
                        <span className="pl-row-source-note">{provenance.fpsNote}</span>
                      ) : null}
                    </span>
                  ) : null}
                </button>
              );
            })}
            {burnInTracks.map((track) => {
              const provenance = formatSubtitleSource(track);
              return (
                <button
                  key={track.index}
                  type="button"
                  role="radio"
                  aria-checked={activeSub === track.index}
                  className={`pl-row${activeSub === track.index ? " is-selected" : ""}`}
                  onClick={() => onSelectSubtitle(track)}
                  data-testid="library-cc-picker-burn-in"
                >
                  <span className="pl-row-check">
                    {activeSub === track.index ? <Icon name="check" /> : null}
                  </span>
                  <span className="pl-row-label">{track.label}</span>
                  <span className="pl-row-source" title={provenance.title || undefined}>
                    Burned in
                  </span>
                </button>
              );
            })}
          </div>
          {subsState === "loading" ? <p className="pl-note">Loading subtitles…</p> : null}
          {subsState === "preparing" ? (
            <p className="pl-note" data-testid="library-cc-picker-preparing">
              {SUBTITLE_PREPARING_NOTE}
            </p>
          ) : null}
          {subsState === "error" && subsError ? (
            <p className="pl-note" role="alert">
              {subsError}
            </p>
          ) : null}
          {subListNote ? (
            <p className="pl-note" data-testid="library-cc-picker-empty">
              {subListNote}
            </p>
          ) : null}
          {onFindMore ? (
            <button
              type="button"
              className="pl-find"
              onClick={onFindMore}
              onKeyDown={keepPressKeys}
              aria-disabled={finding || undefined}
              data-testid="pl-find-more"
            >
              <Icon name="search" />
              {finding ? "Finding subtitles…" : "Find more subtitles…"}
            </button>
          ) : null}
          {finding ? (
            <p className="pl-note" role="status" aria-live="polite">
              {SUBTITLE_SEARCHING}
            </p>
          ) : null}
          {subSearch.state === "error" ? (
            <p className="pl-note pl-note--error" role="alert">
              {subSearch.message}
            </p>
          ) : null}
          {subSearch.state === "ready" && !foundGroups.length ? (
            <p className="pl-note" role="status" data-testid="pl-found-note">
              {subSearch.message}
            </p>
          ) : null}
          {foundGroups.length ? (
            <div ref={foundRef} data-testid="pl-found">
              {foundGroups.map((group) => (
                <div key={group.heading}>
                  <p className="pl-panel-label">{group.heading}</p>
                  <div className="pl-rows" role="radiogroup" aria-label={group.heading}>
                    {group.rows.map((row) => {
                      const selected =
                        subSearch.chosenId === row.id && activeSub === subSearch.chosenTrack;
                      const getting = subSearch.choosingId === row.id;
                      return (
                        <button
                          key={row.id}
                          type="button"
                          role="radio"
                          aria-checked={selected}
                          aria-busy={getting || undefined}
                          aria-disabled={Boolean(subSearch.choosingId) || undefined}
                          className={`pl-row${selected ? " is-selected" : ""}${getting ? " is-preparing" : ""}`}
                          onClick={() => onChooseFound?.(row)}
                          onKeyDown={keepPressKeys}
                          data-testid="pl-found-row"
                        >
                          <span className="pl-row-check">
                            {selected ? <Icon name="check" /> : null}
                          </span>
                          <span className="pl-row-label">
                            {releaseNameParts(row.name).map((part, index) => (
                              <Fragment key={index}>
                                {part}
                                <wbr />
                              </Fragment>
                            ))}
                          </span>
                          <span className="pl-row-source">
                            <span>
                              {getting
                                ? "Getting file…"
                                : formatSubtitleSource({ source: row.source }).label}
                            </span>
                            <span className="pl-row-source-note">{subtitleResultNote(row)}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          ) : null}
          {subSearch.choiceNote ? (
            <p
              className={`pl-note${subSearch.choiceFailed ? " pl-note--error" : ""}`}
              role={subSearch.choiceFailed ? "alert" : "status"}
            >
              {subSearch.choiceNote}
            </p>
          ) : null}
          {subsOn && !activeBurnIn && onDelayChange ? (
            <>
              <p className="pl-panel-label">Subtitle timing</p>
              <div className="pl-stepper" data-testid="library-cc-picker-sync">
                <button
                  type="button"
                  className="pl-step"
                  {...bindStepButton(-SUBTITLE_DELAY_STEP_SEC)}
                  aria-label="Show subtitles earlier"
                  data-testid="library-cc-picker-sync-earlier"
                >
                  <Icon name="remove" />
                </button>
                <span className="pl-step-value" aria-live="polite" data-testid="pl-sync-value">
                  {formatSubtitleDelay(subDelay)}
                </span>
                <button
                  type="button"
                  className="pl-step"
                  {...bindStepButton(SUBTITLE_DELAY_STEP_SEC)}
                  aria-label="Show subtitles later"
                  data-testid="library-cc-picker-sync-later"
                >
                  <Icon name="add" />
                </button>
                <button
                  type="button"
                  className="pl-reset"
                  onKeyDown={keepPressKeys}
                  onClick={() => {
                    stopHold();
                    onDelayChange(0);
                  }}
                  disabled={subDelay === 0}
                  data-testid="pl-sync-reset"
                >
                  Reset
                </button>
              </div>
            </>
          ) : null}
          <div className="pl-style">
            <div>
              <p className="pl-panel-label">Size</p>
              <div className="pl-seg" role="radiogroup" aria-label="Subtitle size">
                {(["s", "m", "l"] as const).map((size) => (
                  <button
                    key={size}
                    type="button"
                    role="radio"
                    aria-checked={subStyle.size === size}
                    className={subStyle.size === size ? "is-selected" : ""}
                    onClick={() => onSubStyle({ size })}
                    data-testid={`pl-size-${size}`}
                  >
                    {size.toUpperCase()}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <p className="pl-panel-label">Position</p>
              <div className="pl-seg" role="radiogroup" aria-label="Subtitle position">
                {(["bottom", "top"] as const).map((position) => (
                  <button
                    key={position}
                    type="button"
                    role="radio"
                    aria-checked={subStyle.position === position}
                    className={subStyle.position === position ? "is-selected" : ""}
                    onClick={() => onSubStyle({ position })}
                    data-testid={`pl-position-${position}`}
                  >
                    {position === "bottom" ? "Bottom" : "Top"}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <p className="pl-panel-label">Color</p>
              <div className="pl-seg" role="radiogroup" aria-label="Subtitle color">
                {SUBTITLE_COLORS.map((color) => (
                  <button
                    key={color}
                    type="button"
                    role="radio"
                    aria-checked={subStyle.color === color}
                    className={subStyle.color === color ? "is-selected" : ""}
                    onClick={() => onSubStyle({ color })}
                    data-testid={`pl-color-${color}`}
                  >
                    <span className="pl-sub-swatch" data-sub-swatch={color} aria-hidden="true" />
                    {color.charAt(0).toUpperCase() + color.slice(1)}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <p className="pl-panel-label">Background</p>
              <div className="pl-seg" role="radiogroup" aria-label="Subtitle background">
                {SUBTITLE_BACKGROUNDS.map((background) => (
                  <button
                    key={background}
                    type="button"
                    role="radio"
                    aria-checked={subStyle.background === background}
                    className={subStyle.background === background ? "is-selected" : ""}
                    onClick={() => onSubStyle({ background })}
                    data-testid={`pl-bg-${background}`}
                  >
                    {background === "box" ? "Box" : background === "solid" ? "Solid" : "Outline"}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </section>
      ) : null}

      <div className="pl-bottom" data-theater-chrome="true">
        <div className="pl-scrub-wrap" data-testid="library-scrubber-row">
          <label
            ref={trackRef}
            className="pl-scrub"
            onPointerMove={onTrackMove}
            onPointerLeave={() => setHover(null)}
          >
            <span className="visually-hidden">Seek</span>
            <span className="pl-scrub-track" aria-hidden="true">
              <span
                className="pl-scrub-buffered"
                style={{ width: `${Math.max(0, Math.min(100, bufferedPct))}%` }}
              />
              <span className="pl-scrub-played" style={{ width: `${playedPct}%` }} />
              <span className="pl-scrub-thumb" style={{ left: `${playedPct}%` }} />
            </span>
            <input
              type="range"
              min={0}
              max={SCRUB_MAX}
              step={1}
              value={Math.max(0, Math.min(SCRUB_MAX, sliderPct))}
              aria-label="Seek"
              aria-valuetext={formatClockMs(nowMs)}
              onPointerDown={onBeginScrub}
              onPointerUp={onEndScrub}
              onPointerCancel={onEndScrub}
              onChange={onScrubInput}
            />
            {hover ? (
              <span
                className={`pl-scrub-tip${hoverCue ? " pl-scrub-tip--thumb" : ""}`}
                style={{ left: `${tipLeftPct}%` }}
                data-testid="pl-scrub-tip"
              >
                {hoverCue ? (
                  <span
                    className="pl-scrub-thumb-frame"
                    style={{ aspectRatio: `${hoverCue.width} / ${hoverCue.height}` }}
                  >
                    {hoverCue.mode === "sprite" ? (
                      <span
                        className="pl-scrub-thumb-sprite"
                        data-testid="pl-scrub-thumb"
                        data-trickplay-mode="sprite"
                        aria-hidden="true"
                        style={{
                          backgroundImage: `url("${hoverCue.url}")`,
                          backgroundSize: `${hoverCue.cols * 100}% ${hoverCue.rows * 100}%`,
                          backgroundPosition: `${hoverCue.bgPosX}% ${hoverCue.bgPosY}%`,
                        }}
                      />
                    ) : (
                      <img
                        className="pl-scrub-thumb-img"
                        src={hoverCue.url}
                        alt=""
                        draggable={false}
                        data-testid="pl-scrub-thumb"
                        data-trickplay-mode="frames"
                      />
                    )}
                  </span>
                ) : null}
                <span className="pl-scrub-time" data-testid="pl-scrub-time">
                  {formatClockMs(hover.ms)}
                </span>
              </span>
            ) : null}
          </label>
          <div className="pl-times">
            <span data-testid="pl-elapsed">{formatClockMs(nowMs)}</span>
            <span data-testid="pl-remaining">{formatRemainingMs(nowMs, durationMs)}</span>
          </div>
        </div>

        <div className="pl-controls" data-testid="library-osd-transport">
          <div className="pl-controls-left">
            <button
              type="button"
              className="pl-play"
              onClick={onTogglePlayback}
              aria-label={playing ? "Pause" : "Play"}
              data-testid="library-play-toggle"
            >
              <Icon name={playing ? "pause" : "play_arrow"} />
            </button>
            <button
              type="button"
              className="pl-icon-btn"
              onClick={() => onSkipBy(-WATCH_SKIP_SECONDS)}
              aria-label={`Skip back ${WATCH_SKIP_SECONDS} seconds`}
              data-testid="library-skip-back"
            >
              <Icon name="replay_10" />
            </button>
            <button
              type="button"
              className="pl-icon-btn"
              onClick={() => onSkipBy(WATCH_SKIP_SECONDS)}
              aria-label={`Skip forward ${WATCH_SKIP_SECONDS} seconds`}
              data-testid="library-skip-forward"
            >
              <Icon name="forward_10" />
            </button>
            {phone ? null : (
              <div className="pl-volume">
                <button
                  type="button"
                  className="pl-icon-btn"
                  onClick={onToggleMute}
                  aria-label={muted ? "Unmute" : "Mute"}
                  data-testid="pl-mute"
                >
                  <Icon name={muted || volume === 0 ? "volume_off" : "volume_up"} />
                </button>
                <input
                  type="range"
                  className="pl-volume-slider"
                  min={0}
                  max={100}
                  step={1}
                  value={muted ? 0 : Math.round(volume * 100)}
                  aria-label="Volume"
                  onChange={(event) => onVolume(Number(event.target.value) / 100)}
                  data-testid="pl-volume"
                />
              </div>
            )}
          </div>
          <div className="pl-controls-right">
            {showNextPill && onNext ? (
              <button
                type="button"
                className="pl-next-pill"
                onClick={onNext}
                data-testid="pl-next-episode"
              >
                <Icon name="skip_next" />
                {nextLabel || "Next episode"}
              </button>
            ) : null}
            <button
              type="button"
              className={`pl-icon-btn${subsOn ? " is-on" : ""}${panel === "subs" ? " is-active" : ""}`}
              onClick={() => toggle("subs")}
              aria-label="Audio & subtitles"
              aria-expanded={panel === "subs"}
              data-testid="library-cc"
            >
              <Icon name="subtitles" />
            </button>
            <div className="pl-menu-wrap">
              <button
                type="button"
                className={`pl-icon-btn${panel === "settings" ? " is-active" : ""}`}
                onClick={() => toggle("settings")}
                aria-label="Settings"
                aria-expanded={panel === "settings"}
                aria-haspopup="true"
                data-testid="pl-settings"
              >
                <Icon name="settings" />
              </button>
              {panel === "settings" ? (
                <section
                  className="pl-menu pl-menu--up pl-settings-panel"
                  aria-label="Playback settings"
                  data-testid="pl-settings-menu"
                >
                  {quality && onSelectQuality ? (
                    <div className="pl-quality-section" data-testid="pl-quality-section">
                      <p className="pl-menu-label">Quality</p>
                      <p className="pl-quality-summary" data-testid="pl-quality-summary">
                        {qualitySwitching ? "Switching quality…" : quality.summary}
                      </p>
                      <div
                        className="pl-quality-list"
                        role="radiogroup"
                        aria-label="Playback quality"
                        aria-busy={qualitySwitching ? "true" : undefined}
                        data-testid="pl-quality-list"
                      >
                        {onSelectAutoQuality ? (
                          <button
                            type="button"
                            role="radio"
                            aria-checked={autoQuality}
                            className={`pl-quality-option${autoQuality ? " is-selected" : ""}`}
                            disabled={qualitySwitching}
                            onClick={onSelectAutoQuality}
                            data-testid="pl-quality-auto"
                          >
                            <span className="pl-row-check">
                              {autoQuality ? <Icon name="check" /> : null}
                            </span>
                            <span className="pl-quality-option-label">Auto</span>
                            <span className="pl-quality-option-meta">
                              {autoQuality && quality.current !== "original"
                                ? quality.available.find((s) => s.id === quality.current)
                                    ?.short_label || quality.current
                                : "Adapts on stalls"}
                            </span>
                          </button>
                        ) : null}
                        {quality.available.map((step) => {
                          const selected = !autoQuality && quality.current === step.id;
                          return (
                            <button
                              key={step.id}
                              type="button"
                              role="radio"
                              aria-checked={selected}
                              className={`pl-quality-option${selected ? " is-selected" : ""}`}
                              disabled={qualitySwitching}
                              onClick={() => onSelectQuality(step.id)}
                              data-testid={`pl-quality-${step.id}`}
                            >
                              <span className="pl-row-check">
                                {selected ? <Icon name="check" /> : null}
                              </span>
                              <span className="pl-quality-option-label">{step.label}</span>
                              {step.id === "original" &&
                              originalQualityMeta(step, quality.source_summary) ? (
                                <span className="pl-quality-option-meta">
                                  {originalQualityMeta(step, quality.source_summary)}
                                </span>
                              ) : null}
                            </button>
                          );
                        })}
                      </div>
                      {qualityError ? (
                        <p
                          className="pl-quality-error"
                          role="alert"
                          data-testid="pl-quality-error"
                        >
                          {qualityError}
                        </p>
                      ) : null}
                    </div>
                  ) : null}
                  <p className="pl-menu-label">Playback speed</p>
                  <div className="pl-speeds" role="radiogroup" aria-label="Playback speed">
                    {PLAYBACK_SPEEDS.map((rate) => (
                      <button
                        key={rate}
                        type="button"
                        role="radio"
                        aria-checked={speed === rate}
                        className={speed === rate ? "is-selected" : ""}
                        onClick={() => onSpeed(rate)}
                        data-testid={`pl-speed-${rate}`}
                      >
                        {speedLabel(rate)}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={onToggleBlackFrame}
                    data-testid="library-black-frame"
                  >
                    {playFrameMenuLabel(blackFrame)}
                  </button>
                  {popOutOfWindow ? (
                    <button
                      type="button"
                      onClick={() => {
                        onOpenPopout?.();
                        onPanel("");
                      }}
                    >
                      {POP_OUT_OF_WINDOW_LABEL}
                    </button>
                  ) : null}
                  {plexHref ? (
                    <a
                      href={plexHref}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={() => onPanel("")}
                    >
                      Open in Plex
                    </a>
                  ) : null}
                </section>
              ) : null}
            </div>
            {showPip ? (
              <button
                type="button"
                className={`pl-icon-btn${pipActive ? " is-on" : ""}`}
                onClick={onPictureInPicture}
                aria-label={pipActive ? "Exit picture in picture" : "Picture in picture"}
                aria-pressed={pipActive}
                data-testid={pipSupported ? "pl-pip" : "library-shrink"}
              >
                <Icon name="picture_in_picture_alt" />
              </button>
            ) : null}
            <button
              type="button"
              className="pl-icon-btn"
              onClick={onFullscreen}
              aria-label={fullscreen ? "Exit fullscreen" : "Fullscreen"}
              data-testid="library-fullscreen"
            >
              <Icon name={fullscreen ? "fullscreen_exit" : "fullscreen"} />
            </button>
          </div>
        </div>
        {titleInfo}
      </div>
    </div>
  );
}
