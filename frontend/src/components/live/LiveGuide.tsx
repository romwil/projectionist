import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
  type TouchEvent,
} from "react";
import {
  formatWallTime,
  guideChannelLabel,
  guideTimeScale,
  programCellStyle,
} from "../../lib/liveChannels.js";
import { liveGuideEmptyCopy } from "../../lib/liveChannelsCopy.js";
import {
  formatGuideCellTime,
  guideCellAccessibleName,
  guideEmptyRowSentence,
  guideFocusKey,
  isGuideCompact,
  isHairlineGuideFiller,
  jumpToNowScrollLeft,
  nextGuideHorizonHours,
  shouldTuneOnCellActivate,
  GUIDE_CELL_INSET_PX,
  GUIDE_COMPACT_MAX_PX,
  GUIDE_GEOMETRY,
  GUIDE_HORIZON_INITIAL_HOURS,
  guideCellSize,
  guideWheelPageDelta,
} from "../../lib/liveGuideUx.js";
import {
  formatProgramEpisodeLabel,
  programTitle,
} from "../../lib/liveProgramDetail.js";
import LiveGuidePreview from "./LiveGuidePreview";
import { LiveSourceIcon } from "./LiveSourceFilter";
import LiveProgramSheet from "./LiveProgramSheet";
import LiveTunerStrip from "./LiveTunerStrip";
import LiveProgramHoverCard, {
  type LiveProgramHoverAnchor,
  type LiveProgramHoverKind,
} from "./LiveProgramHoverCard";
import type { LiveTunerStripData } from "../../lib/liveTunerStrip";

const LONG_PRESS_MS = 480;

export type LiveGuideProgram = {
  title?: string;
  episode?: string | number;
  rating?: string;
  start?: number;
  stop?: number;
  isFlex?: boolean;
  year?: number | string | null;
  [key: string]: unknown;
};

export type LiveGuideChannel = {
  id: string;
  name?: string;
  number?: number | string | null;
  /** Broadcast number with its minor (`6.1`); Projectionist numbers stay whole. */
  numberDisplay?: string | null;
  /** `ota` (antenna) or `projectionist`. */
  source?: string;
  affiliate?: string;
  kind?: string;
  poolNotice?: string;
  programs?: LiveGuideProgram[];
  theme?: string;
  theme_line?: string;
  craft_filters?: Record<string, unknown>;
};

export type LiveGuideData = {
  ready?: boolean;
  reason?: string;
  channels?: LiveGuideChannel[];
  windowStart?: number;
  windowEnd?: number;
  hours?: number;
};

export type LiveGuideProps = {
  guide?: LiveGuideData | null;
  selectedChannelId?: string;
  selectedProgramKey?: string;
  /** Hours already loaded (6 → 9 → 12). */
  horizonHours?: number;
  onExtendHorizon?: (hours: number) => void;
  onSelectChannel?: (channelId: string) => void;
  onFocusProgram?: (channelId: string, program: LiveGuideProgram | null) => void;
  onTune?: (channelId: string, program: LiveGuideProgram | null) => void;
  /** Guide opened from Watch — video stays in the preview slot. */
  watching?: boolean;
  watchingChannelId?: string;
  videoSlot?: ReactNode;
  onBackFullscreen?: () => void;
  /** Bump to scroll the grid back to now (the page header's "Jump to now"). */
  jumpSignal?: number;
  /** Both sources have channels: source icons and the wider channel column (live-antenna boards). */
  showSources?: boolean;
  /** Optional real antenna tuner telemetry; hidden when absent. */
  tunerStatus?: LiveTunerStripData | null;
};

type GuideHover = {
  program: LiveGuideProgram;
  kind: LiveProgramHoverKind;
  anchor: LiveProgramHoverAnchor;
};

/**
 * Dual-axis Live Guide: select ≠ tune, sticky ruler/channel/now-line,
 * hairline fillers, Jump/Home, program sheet, preview header.
 */
export default function LiveGuide({
  guide,
  selectedChannelId = "",
  selectedProgramKey = "",
  horizonHours = GUIDE_HORIZON_INITIAL_HOURS,
  onExtendHorizon,
  onSelectChannel,
  onFocusProgram,
  onTune,
  watching = false,
  watchingChannelId = "",
  videoSlot = null,
  onBackFullscreen,
  jumpSignal = 0,
  showSources = false,
  tunerStatus = null,
}: LiveGuideProps) {
  const gridRef = useRef<HTMLDivElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const hoverLeaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const longPressTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const keyboardNavRef = useRef(false);
  const initialJumpDoneRef = useRef(false);
  const [focusRow, setFocusRow] = useState(0);
  const [focusCol, setFocusCol] = useState(0);
  const [focusKey, setFocusKey] = useState("");
  /** Until the person focuses a cell, the first click must not count as a second tap. */
  const [focusCommitted, setFocusCommitted] = useState(false);
  const [nowMs, setNowMs] = useState(Date.now());
  const [hover, setHover] = useState<GuideHover | null>(null);
  const [sheet, setSheet] = useState<{
    channel: LiveGuideChannel;
    program: LiveGuideProgram;
  } | null>(null);
  const [viewportWidth, setViewportWidth] = useState(
    typeof window !== "undefined" ? window.innerWidth : 1200,
  );
  const compact = isGuideCompact(viewportWidth);
  const geometry = compact ? GUIDE_GEOMETRY.compact : GUIDE_GEOMETRY.wide;
  const PX_PER_HOUR = geometry.pxPerHour;

  function cancelHoverLeave() {
    if (hoverLeaveTimer.current) {
      clearTimeout(hoverLeaveTimer.current);
      hoverLeaveTimer.current = null;
    }
  }

  function scheduleHoverLeave() {
    cancelHoverLeave();
    hoverLeaveTimer.current = setTimeout(() => setHover(null), 160);
  }

  useEffect(() => () => {
    cancelHoverLeave();
    if (longPressTimer.current) clearTimeout(longPressTimer.current);
  }, []);

  useEffect(() => {
    function onResize() {
      setViewportWidth(window.innerWidth);
    }
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const channels = guide?.channels || [];
  const windowStart = guide?.windowStart ?? Date.now() / 1000;
  const windowEnd = guide?.windowEnd ?? windowStart + horizonHours * 3600;
  const scale = useMemo(
    () => guideTimeScale(windowStart, windowEnd, PX_PER_HOUR),
    [windowStart, windowEnd, PX_PER_HOUR],
  );
  const gridWidth = scale.width;

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!channels.length) return;
    const idx = channels.findIndex((c) => c.id === selectedChannelId);
    if (idx >= 0) setFocusRow(idx);
  }, [selectedChannelId, channels]);

  useEffect(() => {
    if (!keyboardNavRef.current) return;
    keyboardNavRef.current = false;
    const root = gridRef.current;
    const active = typeof document !== "undefined" ? document.activeElement : null;
    if (!root || !active || !root.contains(active) || !active.classList.contains("live-guide-cell")) return;
    const next = root.querySelector<HTMLElement>(`[data-guide-cell="${focusRow}:${focusCol}"]`);
    if (next && next !== active) next.focus({ preventScroll: false });
  }, [focusRow, focusCol]);

  const nowLineLeft = scale.xForTime(nowMs / 1000);

  const focusedChannel = channels[focusRow] || null;
  const focusedProgram = focusedChannel?.programs?.[focusCol] || null;

  useEffect(() => {
    if (!focusedChannel) return;
    onFocusProgram?.(focusedChannel.id, focusedProgram || null);
  }, [focusedChannel?.id, focusCol, focusedProgram, onFocusProgram]);

  const jumpToNow = useCallback(() => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    scroller.scrollLeft = jumpToNowScrollLeft({
      nowX: nowLineLeft,
      viewportWidth: scroller.clientWidth,
    });
  }, [nowLineLeft]);

  useEffect(() => {
    // Only jump to now on initial mount, explicit Jump to now, or layout density change —
    // never snap scrollLeft back to Now when extending the horizon or refreshing in place.
    if (!guide?.ready) return undefined;
    if (initialJumpDoneRef.current && jumpSignal === 0) return undefined;
    initialJumpDoneRef.current = true;
    const t = requestAnimationFrame(() => jumpToNow());
    return () => cancelAnimationFrame(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- on initial ready, explicit jumpSignal, or density change
  }, [guide?.ready, jumpSignal, PX_PER_HOUR]);

  useEffect(() => {
    const scroller = scrollRef.current;
    if (!scroller) return undefined;
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey) return; // pinch-zoom
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? window.innerHeight : 1;
      const dy = guideWheelPageDelta({
        deltaX: event.deltaX,
        deltaY: event.deltaY,
        scrollTop: scroller.scrollTop,
        scrollHeight: scroller.scrollHeight,
        clientHeight: scroller.clientHeight,
      });
      if (!dy) return;
      event.preventDefault();
      window.scrollBy({ top: dy * unit, left: 0, behavior: "instant" as ScrollBehavior });
    };
    scroller.addEventListener("wheel", onWheel, { passive: false });
    return () => scroller.removeEventListener("wheel", onWheel);
  }, []);

  function onScrollExtend() {
    const scroller = scrollRef.current;
    if (!scroller || !onExtendHorizon) return;
    const { scrollLeft, clientWidth, scrollWidth } = scroller;
    if (scrollWidth <= 0) return;
    if ((scrollLeft + clientWidth) / scrollWidth < 0.82) return;
    const next = nextGuideHorizonHours(horizonHours);
    if (next != null) onExtendHorizon(next);
  }

  function focusCell(row: number, col: number, program?: LiveGuideProgram | null) {
    const channel = channels[row];
    if (!channel) return;
    const prog = program ?? channel.programs?.[col] ?? null;
    setFocusRow(row);
    setFocusCol(col);
    const key = guideFocusKey(channel.id, prog, col);
    setFocusKey(key);
    setFocusCommitted(true);
    onSelectChannel?.(channel.id);
  }

  function tuneAt(row: number, col: number) {
    const channel = channels[row];
    if (!channel) return;
    const program = channel.programs?.[col] || null;
    onSelectChannel?.(channel.id);
    onTune?.(channel.id, program);
  }

  function tuneStation(row: number) {
    const channel = channels[row];
    if (!channel) return;
    const nowSec = nowMs / 1000;
    const programs = channel.programs || [];
    const current =
      programs.find((p) => {
        const s = Number(p.start);
        const e = Number(p.stop ?? (p as any).ends_at);
        return Number.isFinite(s) && Number.isFinite(e) && s <= nowSec && e > nowSec;
      }) ||
      programs[0] ||
      null;
    setFocusRow(row);
    setFocusCol(0);
    setFocusKey(guideFocusKey(channel.id, current, 0));
    onSelectChannel?.(channel.id);
    onTune?.(channel.id, current);
  }

  function openSheet(channel: LiveGuideChannel, program: LiveGuideProgram) {
    if (!program || program.isFlex) return;
    setSheet({ channel, program });
    setHover(null);
  }

  function placeHover(
    program: LiveGuideProgram | undefined,
    event: MouseEvent<HTMLElement>,
    kind: LiveProgramHoverKind = "guide",
  ) {
    // Wide layouts: preview replaces the hover card.
    if (!compact) {
      setHover(null);
      return;
    }
    cancelHoverLeave();
    if (!program || program.isFlex) {
      setHover(null);
      return;
    }
    const rect = event.currentTarget?.getBoundingClientRect?.();
    if (!rect) return;
    setHover({
      program,
      kind,
      anchor: { top: rect.top, bottom: rect.bottom, left: rect.left },
    });
  }

  function onCellActivate(
    row: number,
    col: number,
    program: LiveGuideProgram,
    { forceTune = false, fromTouch = false }: { forceTune?: boolean; fromTouch?: boolean } = {},
  ) {
    const channel = channels[row];
    if (!channel) return;
    const key = guideFocusKey(channel.id, program, col);

    // Mouse: single click focuses; double-click (forceTune) tunes. Touch wide: second tap tunes.
    if (forceTune) {
      tuneAt(row, col);
      return;
    }

    if (compact && fromTouch) {
      focusCell(row, col, program);
      openSheet(channel, program);
      return;
    }

    if (
      fromTouch &&
      focusCommitted &&
      shouldTuneOnCellActivate({ focusedKey: focusKey, cellKey: key })
    ) {
      tuneAt(row, col);
      return;
    }
    focusCell(row, col, program);
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (!channels.length) return;
    const key = event.key;
    if (key === "ArrowUp") {
      event.preventDefault();
      keyboardNavRef.current = true;
      setFocusCommitted(true);
      setFocusRow((row) => Math.max(0, row - 1));
    } else if (key === "ArrowDown") {
      event.preventDefault();
      keyboardNavRef.current = true;
      setFocusCommitted(true);
      setFocusRow((row) => Math.min(channels.length - 1, row + 1));
    } else if (key === "ArrowLeft") {
      event.preventDefault();
      keyboardNavRef.current = true;
      setFocusCommitted(true);
      setFocusCol((col) => Math.max(0, col - 1));
    } else if (key === "ArrowRight") {
      event.preventDefault();
      keyboardNavRef.current = true;
      setFocusCommitted(true);
      const maxCol = Math.max(0, (channels[focusRow]?.programs?.length || 1) - 1);
      setFocusCol((col) => Math.min(maxCol, col + 1));
    } else if (key === "PageUp") {
      event.preventDefault();
      const scroller = scrollRef.current;
      if (scroller) scroller.scrollLeft = Math.max(0, scroller.scrollLeft - PX_PER_HOUR);
    } else if (key === "PageDown") {
      event.preventDefault();
      const scroller = scrollRef.current;
      if (scroller) scroller.scrollLeft += PX_PER_HOUR;
    } else if (key === "Home") {
      event.preventDefault();
      jumpToNow();
    } else if (key === "Enter") {
      event.preventDefault();
      tuneAt(focusRow, focusCol);
    } else if (key === "i" || key === "I") {
      event.preventDefault();
      const ch = channels[focusRow];
      const prog = ch?.programs?.[focusCol];
      if (ch && prog) openSheet(ch, prog);
    } else if (key === "Escape" && watching) {
      event.preventDefault();
      onBackFullscreen?.();
    }
  }

  // Keep focusKey in sync when arrows move focus — only after a committed focus.
  useEffect(() => {
    if (!focusCommitted) return;
    const ch = channels[focusRow];
    const prog = ch?.programs?.[focusCol];
    if (!ch) return;
    setFocusKey(guideFocusKey(ch.id, prog || null, focusCol));
  }, [focusRow, focusCol, channels, focusCommitted]);

  if (!guide?.ready) {
    const empty = liveGuideEmptyCopy(guide?.reason);
    return (
      <div className="live-guide-empty" data-testid="live-guide-empty">
        <h2>{empty.title}</h2>
        <p>{empty.body}</p>
      </div>
    );
  }

  const rowsStyle = {
    width: gridWidth,
    "--guide-slot-px": `${scale.pxPerSlot}px`,
    "--guide-hour-px": `${scale.pxPerHour}px`,
  } as CSSProperties;
  const guideStyle = {
    "--guide-row-px": `${geometry.rowPx}px`,
    "--guide-rail-px": `${showSources ? (compact ? 100 : 200) : geometry.railPx}px`,
  } as CSSProperties;

  const nowSecForPreview = nowMs / 1000;
  const playingChannel =
    watching && watchingChannelId
      ? channels.find((c) => c.id === watchingChannelId) || null
      : null;
  const playingProgram = playingChannel
    ? playingChannel.programs?.find((p) => {
        const s = Number(p.start);
        const e = Number(p.stop ?? (p as any).ends_at);
        return Number.isFinite(s) && Number.isFinite(e) && s <= nowSecForPreview && e > nowSecForPreview;
      }) ||
      (playingChannel as any).now ||
      playingChannel.programs?.[0] ||
      null
    : null;
  // Top detail pane only changes for a playing show — never on hover over other guide entries.
  const previewChannel = playingChannel || channels[0] || null;
  const previewProgram = playingChannel
    ? playingProgram
    : previewChannel?.programs?.find((p) => {
        const s = Number(p.start);
        const e = Number(p.stop ?? (p as any).ends_at);
        return Number.isFinite(s) && Number.isFinite(e) && s <= nowSecForPreview && e > nowSecForPreview;
      }) ||
      previewChannel?.programs?.[0] ||
      null;
  const previewWatching = Boolean(playingChannel);

  return (
    <div
      className={`live-guide${compact ? " live-guide--compact" : " live-guide--wide"}`}
      data-testid="live-guide"
      data-compact={compact ? "true" : "false"}
      role="grid"
      aria-label="Live guide"
      tabIndex={0}
      ref={gridRef}
      onKeyDown={onKeyDown}
      style={guideStyle}
    >
      <LiveGuidePreview
        channel={previewChannel}
        program={previewProgram}
        watching={previewWatching}
        videoSlot={previewWatching ? videoSlot : null}
        compact={compact}
        viewportWidth={viewportWidth}
        onWatch={() => {
          if (previewChannel) onTune?.(previewChannel.id, previewProgram || null);
        }}
        onBackFullscreen={onBackFullscreen}
        onDetails={() => {
          if (previewChannel && previewProgram) openSheet(previewChannel, previewProgram);
        }}
      />

      <div
        className="live-guide-scroll"
        ref={scrollRef}
        onScroll={onScrollExtend}
        data-testid="live-guide-scroll"
      >
        <div className="live-guide-rail">
          <button
            type="button"
            className="live-guide-rail-corner"
            data-testid="live-guide-jump-now"
            aria-label="Jump to now"
            onClick={jumpToNow}
          >
            Now ▸
          </button>
          {channels.map((channel, row) => (
            <button
              key={channel.id}
              type="button"
              className={`live-guide-station${channel.kind === "weather" ? " live-guide-station--weather" : ""}${
                channel.id === selectedChannelId || row === focusRow ? " is-active" : ""
              }${row === focusRow ? " is-focused-row" : ""}`}
              onClick={() => tuneStation(row)}
              onKeyDown={(event) => {
                if (event.key === "Enter" || event.key === " ") event.stopPropagation();
              }}
              aria-label={`Tune to ${showSources ? (channel.source === "ota" ? "Antenna channel " : "Projectionist channel ") : ""}${guideChannelLabel(channel)}${channel.poolNotice ? `. ${channel.poolNotice}` : ""}`}
              title={channel.poolNotice || `Tune to ${guideChannelLabel(channel)}`}
              data-testid="live-guide-station"
            >
              {showSources ? <LiveSourceIcon source={channel.source} /> : null}
              <span className="live-guide-station-num">{channel.numberDisplay ?? channel.number ?? "—"}</span>
              <span className="live-guide-station-name">
                {channel.name}
                {watching && channel.id === watchingChannelId ? (
                  <span className="live-guide-station-playing" data-testid="live-guide-station-playing">
                    ● playing
                  </span>
                ) : null}
              </span>
              {channel.poolNotice ? (
                <span className="live-guide-station-notice" data-testid="live-guide-pool-notice">
                  {channel.poolNotice}
                </span>
              ) : null}
            </button>
          ))}
        </div>

        <div className="live-guide-grid-wrap" style={{ width: gridWidth }}>
          <div className="live-guide-timeline" style={{ width: gridWidth }}>
            {scale.marks.map((mark: number) => (
              <span
                key={mark}
                className="live-guide-tick"
                style={{ left: `${scale.xForTime(mark)}px`, width: `${scale.pxPerSlot}px` }}
              >
                {formatWallTime(mark)}
              </span>
            ))}
            {nowLineLeft >= 0 && nowLineLeft <= gridWidth ? (
              <span
                className="live-guide-now-pill"
                // Centred on the now line, but never tucked under the channel column.
                style={{ left: `${Math.max(nowLineLeft, 30)}px` }}
                data-testid="live-guide-now-pill"
              >
                {formatWallTime(nowMs / 1000)}
              </span>
            ) : null}
          </div>

          <div className="live-guide-rows" style={rowsStyle} data-testid="live-guide-rows">
            {nowLineLeft >= 0 && nowLineLeft <= gridWidth ? (
              <div
                className="live-guide-now-line"
                style={{ left: `${nowLineLeft}px` }}
                data-testid="live-guide-now-line"
              />
            ) : null}
            {channels.map((channel, row) => {
              const programs = channel.programs || [];
              const empty = programs.length === 0;
              return (
                <div
                  key={channel.id}
                  className={`live-guide-row${row === focusRow ? " is-focused" : ""}`}
                  data-testid="live-guide-row"
                  role="row"
                  style={{ contain: "layout paint" }}
                >
                  {empty ? (
                    <p className="live-guide-row-empty" data-testid="live-guide-row-empty">
                      {guideEmptyRowSentence(channel)}
                    </p>
                  ) : null}
                  {programs.map((program, col) => {
                    const span = programCellStyle(
                      program,
                      scale.gridStart,
                      scale.gridEnd,
                      PX_PER_HOUR,
                    ) as { left?: string; width?: string; display?: string };
                    const spanWidth = parseFloat(String(span.width ?? "0")) || 0;
                    // The board draws each cell 2 px inside its time span.
                    const style: CSSProperties = span.display
                      ? { display: "none" }
                      : {
                          left: `${(parseFloat(String(span.left)) || 0) + GUIDE_CELL_INSET_PX}px`,
                          width: `${Math.max(1, spanWidth - 2 * GUIDE_CELL_INSET_PX)}px`,
                        };
                    const size = guideCellSize(spanWidth);
                    const title = programTitle(program) || program.title;
                    const episodeLabel =
                      formatProgramEpisodeLabel(program) || program.episode || "";
                    const key = `${channel.id}:${program.start}:${title}`;
                    const focused = row === focusRow && col === focusCol;
                    const timeRange = formatGuideCellTime(program, {
                      nowMs,
                      windowStartSec: scale.gridStart,
                    });
                    const accessibleName = guideCellAccessibleName(channel, program, {
                      nowMs,
                      windowStartSec: scale.gridStart,
                    });
                    const pad = Boolean(program.isFlex || program.is_flex);
                    const noGuide = Boolean(program.isLiveBroadcast);
                    const hairline = !noGuide && (pad || isHairlineGuideFiller(program));
                    const startSec = Number(program.start);
                    const stopSec = Number(program.stop ?? program.ends_at);
                    const nowSec = nowMs / 1000;
                    const isAiringNow =
                      Number.isFinite(startSec) &&
                      Number.isFinite(stopSec) &&
                      startSec <= nowSec &&
                      stopSec > nowSec;
                    const isCurrent =
                      !hairline &&
                      isAiringNow &&
                      (watching && watchingChannelId
                        ? channel.id === watchingChannelId
                        : row === focusRow);
                    return (
                      <button
                        key={key}
                        type="button"
                        role="gridcell"
                        className={`live-guide-cell${focused ? " is-focused" : ""}${
                          key === selectedProgramKey ? " is-selected" : ""
                        }${isCurrent ? " is-current" : ""}${pad ? " is-flex" : ""}${
                          hairline ? " is-hairline" : ""
                        }${noGuide ? " is-no-guide" : ""}${
                          timeRange.startsWith("◂") ? " is-ongoing" : ""
                        } is-${size}`}
                        style={style}
                        onClick={() =>
                          onCellActivate(row, col, program, {
                            // Compact: first tap opens the sheet (SELECT ≠ TUNE).
                            fromTouch: compact,
                          })
                        }
                        onDoubleClick={(event) => {
                          event.preventDefault();
                          onCellActivate(row, col, program, { forceTune: true });
                        }}
                        onMouseEnter={(event) => {
                          // Never mutate focus/selectedChannel/top preview on hover.
                          placeHover(program, event);
                        }}
                        onMouseLeave={scheduleHoverLeave}
                        onFocus={() => focusCell(row, col, program)}
                        onBlur={scheduleHoverLeave}
                        onTouchStart={() => {
                          if (longPressTimer.current) clearTimeout(longPressTimer.current);
                          longPressTimer.current = setTimeout(() => {
                            openSheet(channel, program);
                          }, LONG_PRESS_MS);
                        }}
                        onTouchEnd={(event: TouchEvent<HTMLButtonElement>) => {
                          if (longPressTimer.current) {
                            clearTimeout(longPressTimer.current);
                            longPressTimer.current = null;
                          }
                          // Compact: treat as tap → sheet (handled in onClick with fromTouch —
                          // touch devices also fire click; mark via data attr).
                          void event;
                        }}
                        onTouchCancel={() => {
                          if (longPressTimer.current) {
                            clearTimeout(longPressTimer.current);
                            longPressTimer.current = null;
                          }
                        }}
                        data-testid={noGuide ? "live-cell-no-guide" : "live-guide-cell"}
                        data-guide-cell={`${row}:${col}`}
                        data-hairline={hairline ? "true" : undefined}
                        data-current={isCurrent ? "true" : undefined}
                        data-size={size}
                        aria-label={accessibleName || undefined}
                        title={
                          noGuide
                            ? "Live broadcast · No guide for this channel"
                            : hairline
                            ? "Filler"
                            : [title, episodeLabel, timeRange].filter(Boolean).join(" · ")
                        }
                      >
                        {noGuide ? (
                          size === "sliver" ? null : (
                            <>
                              <span className="live-guide-cell-title">Live broadcast</span>
                              {size === "full" ? (
                                <span className="live-guide-cell-time">
                                  {compact ? "No guide" : "No guide for this channel"}
                                </span>
                              ) : null}
                            </>
                          )
                        ) : hairline ? (
                          <>
                            <span className="live-guide-cell-hairline" aria-hidden="true" />
                            {spanWidth >= 64 ? (
                              <span className="live-guide-cell-pad-label">Filler</span>
                            ) : null}
                          </>
                        ) : size === "sliver" ? null : (
                          <>
                            <span className="live-guide-cell-head">
                              {program?.special ? (
                                <span
                                  className="live-guide-cell-special"
                                  data-testid="live-guide-cell-special"
                                  title="Special"
                                  aria-label="Special"
                                >
                                  ★
                                </span>
                              ) : null}
                              <span className="live-guide-cell-title">{title}</span>
                              {isCurrent && size === "full" && spanWidth >= 140 ? (
                                <span
                                  className="live-tally is-on"
                                  data-testid="live-guide-cell-tally"
                                >
                                  <i aria-hidden="true" />
                                  LIVE
                                </span>
                              ) : null}
                            </span>
                            {size === "full" && timeRange ? (
                              <span className="live-guide-cell-time" data-testid="live-guide-cell-time">
                                {timeRange}
                              </span>
                            ) : null}
                            {focused && size === "full" ? (
                              <span
                                className="live-guide-cell-info"
                                aria-hidden="true"
                                onClick={(event) => {
                                  event.stopPropagation();
                                  openSheet(channel, program);
                                }}
                              >
                                i
                              </span>
                            ) : null}
                          </>
                        )}
                      </button>
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>
      </div>

      <LiveTunerStrip data={tunerStatus} />

      {compact ? (
        <LiveProgramHoverCard
          program={hover?.program}
          kind={hover?.kind || "guide"}
          open={Boolean(hover)}
          anchor={hover?.anchor}
          onKeepAlive={cancelHoverLeave}
          onClose={() => setHover(null)}
        />
      ) : null}

      <LiveProgramSheet
        open={Boolean(sheet)}
        channel={sheet?.channel || null}
        program={sheet?.program || null}
        onClose={() => setSheet(null)}
        onWatch={() => {
          if (!sheet) return;
          onTune?.(sheet.channel.id, sheet.program);
          setSheet(null);
        }}
      />
    </div>
  );
}

export { GUIDE_COMPACT_MAX_PX };
