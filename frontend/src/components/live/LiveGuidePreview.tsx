import { useEffect, useMemo, useState, type ReactNode } from "react";
import TitleDetailLink from "../TitleDetailLink";
import {
  formatGuideProgramTimeRange,
  formatWallTime,
  isFutureGuideProgram,
} from "../../lib/liveChannels.js";
import {
  GUIDE_PREVIEW_SETTLE_MS,
  guideThemeLine,
  isGuideCompact,
} from "../../lib/liveGuideUx.js";
import {
  buildProgramHoverModel,
  formatProgramEpisodeLabel,
  programDigInItem,
  programTitle,
} from "../../lib/liveProgramDetail.js";
import LiveTuneShare from "./LiveTuneShare";
import LiveAiringWhy from "./LiveAiringWhy";

export type LiveGuidePreviewProgram = {
  title?: string;
  year?: number | string | null;
  rating?: string;
  content_rating?: string;
  overview?: string;
  summary?: string;
  start?: number;
  stop?: number;
  ends_at?: number;
  isFlex?: boolean;
  is_flex?: boolean;
  poster_url?: string;
  art_url?: string;
  backdrop_url?: string;
  genre?: string;
  runtime?: string | number;
  duration_seconds?: number;
  durationSeconds?: number;
  [key: string]: unknown;
};

export type LiveGuidePreviewChannel = {
  id: string;
  name?: string;
  number?: number | string | null;
  theme?: string;
  theme_line?: string;
  craft_filters?: Record<string, unknown>;
  numberDisplay?: string | null;
  source?: string;
  affiliate?: string;
  [key: string]: unknown;
};

export type LiveGuidePreviewProps = {
  channel?: LiveGuidePreviewChannel | null;
  program?: LiveGuidePreviewProgram | null;
  /** When true, the live video fills the art slot (Guide from Watch). */
  watching?: boolean;
  /** Slot for the mounted LivePlayer video (parent positions the player). */
  videoSlot?: ReactNode;
  compact?: boolean;
  viewportWidth?: number;
  onWatch?: () => void;
  onBackFullscreen?: () => void;
  onDetails?: () => void;
};

function runtimeLabel(program: LiveGuidePreviewProgram | null | undefined): string {
  if (!program) return "";
  if (program.runtime != null && String(program.runtime).trim()) {
    return String(program.runtime).trim();
  }
  const sec = Number(program.durationSeconds ?? program.duration_seconds);
  if (!Number.isFinite(sec) || sec <= 0) return "";
  const mins = Math.round(sec / 60);
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m ? `${h}h ${m}m` : `${h}h`;
}

/** The art for the preview: a backdrop fills the 16:9 frame; a poster alone sits blurred behind itself. */
function artFor(program: LiveGuidePreviewProgram | null | undefined): { src: string; poster: boolean } {
  if (!program) return { src: "", poster: false };
  const wide = String(program.art_url || program.backdrop_url || "").trim();
  if (wide) return { src: wide, poster: false };
  const poster = String(program.poster_url || "").trim();
  return { src: poster, poster: Boolean(poster) };
}

function progressPct(program: LiveGuidePreviewProgram | null | undefined, nowSec: number): number {
  const start = Number(program?.start);
  const stop = Number(program?.stop ?? program?.ends_at);
  if (!Number.isFinite(start) || !Number.isFinite(stop) || stop <= start) return 0;
  return Math.max(0, Math.min(100, ((nowSec - start) / (stop - start)) * 100));
}

/** Antenna channel with no programme art: its logo, else its call sign on a tile. */
function ChannelArt({ channel, className = "" }: { channel: LiveGuidePreviewChannel; className?: string }) {
  const logo = String(channel.icon_url || channel.logo_url || "").trim();
  const mark = String(channel.callsign || channel.name || "").trim();
  return (
    <div className={`live-guide-preview-art-empty live-guide-preview-chart ${className}`.trim()} aria-hidden="true">
      {logo ? (
        <img className="live-guide-preview-chlogo" src={logo} alt="" />
      ) : mark ? (
        <span className="live-guide-preview-callsign">{mark}</span>
      ) : null}
    </div>
  );
}

function PreviewArt({
  program,
  channel = null,
  className = "",
}: {
  program: LiveGuidePreviewProgram | null;
  channel?: LiveGuidePreviewChannel | null;
  className?: string;
}) {
  const art = artFor(program);
  if (!art.src && channel?.source === "ota") return <ChannelArt channel={channel} className={className} />;
  if (!art.src) return <div className={`live-guide-preview-art-empty ${className}`.trim()} aria-hidden="true" />;
  if (!art.poster) return <img className={`live-guide-preview-img ${className}`.trim()} src={art.src} alt="" />;
  return (
    <span className={`live-guide-preview-poster ${className}`.trim()} aria-hidden="true">
      <img className="live-guide-preview-poster-blur" src={art.src} alt="" />
      <img className="live-guide-preview-poster-sharp" src={art.src} alt="" />
    </span>
  );
}

/**
 * Art-first preview header for the Live Guide.
 * Updates after {@link GUIDE_PREVIEW_SETTLE_MS} of settled focus so arrow runs
 * do not flicker. Wide layouts retire the hover card; compact uses a slim strip.
 */
export default function LiveGuidePreview({
  channel = null,
  program = null,
  watching = false,
  videoSlot = null,
  compact: compactProp,
  viewportWidth,
  onWatch,
  onBackFullscreen,
  onDetails,
}: LiveGuidePreviewProps) {
  const compact =
    compactProp ??
    (viewportWidth != null ? isGuideCompact(viewportWidth) : false);

  const [settled, setSettled] = useState({ channel, program, watching });
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled({ channel, program, watching });
    }, GUIDE_PREVIEW_SETTLE_MS);
    return () => clearTimeout(timer);
  }, [channel, program, watching]);

  const ch = settled.channel;
  const prog = settled.program;
  const isWatching = settled.watching;
  const model = useMemo(
    () => (prog && !prog.isFlex && !prog.is_flex ? buildProgramHoverModel(prog, { kind: "guide" }) : null),
    [prog],
  );
  const digIn = prog ? programDigInItem(prog) : null;
  const title = programTitle(prog) || String(prog?.title || "").trim() || "Nothing selected";
  const year = Number(prog?.year);
  const yearLabel = Number.isFinite(year) && year > 1000 ? String(year) : "";
  const episode = formatProgramEpisodeLabel(prog);
  const antenna = ch?.source === "ota";
  const chNumber = ch ? (ch.numberDisplay ?? ch.number) : null;
  // Antenna: the affiliate line (affiliate · call sign) replaces the Craft theme line.
  const theme = antenna
    ? [String(ch?.affiliate || "").trim(), String(ch?.name || "").trim()].filter(Boolean).join(" · ")
    : guideThemeLine(ch);
  const antennaGlyph = antenna ? (
    <span className="material-symbols-outlined live-guide-preview-src" aria-hidden="true">
      settings_input_antenna
    </span>
  ) : null;
  const stop = Number(prog?.stop ?? prog?.ends_at);
  const endsLabel = Number.isFinite(stop) ? formatWallTime(stop) : "";
  const timeRange = formatGuideProgramTimeRange(prog);
  const isFuture = isFutureGuideProgram(prog);
  const rating = String(prog?.content_rating || prog?.rating || "").trim();
  const genre = String(prog?.genre || "").trim();
  const runtime = runtimeLabel(prog);
  const metaBits = [timeRange, genre, rating, runtime].filter(Boolean);
  const eyebrow = ch
    ? `${isFuture ? "UPCOMING" : "ON NOW"} · CHANNEL ${chNumber != null ? chNumber : "—"}${antenna ? " · ANTENNA" : ""}`
    : "LIVE GUIDE";
  const overview = String(prog?.overview || prog?.summary || model?.overview || "").trim();
  const progress = progressPct(prog, Date.now() / 1000);
  const compactMeta = [chNumber != null ? `Ch ${chNumber}` : ch?.name, timeRange].filter(Boolean).join(" · ");

  if (compact) {
    return (
      <header
        className="live-guide-preview live-guide-preview--compact"
        data-testid="live-guide-preview"
        aria-live="polite"
      >
        <div className="live-guide-preview-strip">
          {isWatching && videoSlot ? (
            <div className="live-guide-preview-thumb live-guide-preview-thumb--video" data-testid="live-guide-preview-video">
              {videoSlot}
              <span className="live-guide-preview-watching-badge">● WATCHING</span>
            </div>
          ) : (
            <div className="live-guide-preview-thumb">
              <PreviewArt program={prog} channel={ch} />
              {endsLabel && !isFuture ? (
                <span className="live-guide-preview-live-badge live-tally is-on">
                  <i aria-hidden="true" />
                  LIVE
                </span>
              ) : null}
            </div>
          )}
          <div className="live-guide-preview-strip-copy">
            <p className="live-guide-preview-strip-title">
              {title}
              {yearLabel ? <span className="live-guide-preview-year"> ({yearLabel})</span> : null}
            </p>
            <p className="live-guide-preview-strip-meta">{compactMeta}</p>
            {isWatching ? (
              <button
                type="button"
                className="live-guide-btn live-guide-btn--primary live-guide-btn--small"
                data-testid="live-guide-preview-back"
                onClick={onBackFullscreen}
              >
                Back
              </button>
            ) : (
              <button
                type="button"
                className="live-guide-btn live-guide-btn--primary live-guide-btn--small"
                data-testid="live-guide-preview-watch"
                onClick={onWatch}
                disabled={!ch?.id}
              >
                {isFuture ? "Tune" : "▶ Watch"}
              </button>
            )}
          </div>
        </div>
      </header>
    );
  }

  return (
    <header
      className={`live-guide-preview${isWatching ? " live-guide-preview--watching" : ""}`}
      data-testid="live-guide-preview"
      aria-live="polite"
    >
      <div className="live-guide-preview-art" data-testid="live-guide-preview-art">
        {isWatching && videoSlot ? (
          <div className="live-guide-preview-video" data-testid="live-guide-preview-video">
            {videoSlot}
          </div>
        ) : (
          <PreviewArt program={prog} channel={ch} />
        )}
        <span className="live-guide-preview-shade" aria-hidden="true" />
        {isWatching ? (
          <>
            {ch?.name ? (
              <span className="live-guide-preview-channel-foot">
                {ch?.number != null ? `${ch.number} · ` : ""}
                {ch.name}
              </span>
            ) : null}
          </>
        ) : (
          <>
            {chNumber != null || ch?.name ? (
              <span className="live-guide-preview-channel-chip">
                {antennaGlyph}
                {chNumber != null ? `${chNumber} · ` : ""}
                {ch?.name || "Channel"}
              </span>
            ) : null}
            {endsLabel && !isFuture ? (
              <span className="live-guide-preview-live-badge live-tally is-on">
                <i aria-hidden="true" />
                LIVE · {timeRange || `ends ${endsLabel}`}
              </span>
            ) : null}
            {progress > 0 ? (
              <span
                className="live-guide-preview-progress"
                style={{ width: `${progress}%` }}
                data-testid="live-guide-preview-progress"
              />
            ) : null}
          </>
        )}
      </div>

      <div className="live-guide-preview-details">
        <p className="live-guide-preview-eyebrow">
          {antennaGlyph}
          {eyebrow}
        </p>
        <h2 className="live-guide-preview-title">
          {title}
          {yearLabel ? <span className="live-guide-preview-year"> ({yearLabel})</span> : null}
        </h2>
        {episode ? <p className="live-guide-preview-episode">{episode}</p> : null}
        {metaBits.length ? (
          <p className="live-guide-preview-meta">{metaBits.join(" · ")}</p>
        ) : null}
        {overview ? (
          <p className="live-guide-preview-synopsis">{overview}</p>
        ) : null}
        {model?.why ? (
          <LiveAiringWhy
            channelId={String(ch?.id || "")}
            airingId={String(prog?.airing_id || "")}
            why={model.why}
          />
        ) : null}
        {theme ? (
          <p className="live-guide-preview-theme" data-testid="live-guide-preview-theme">
            {theme}
          </p>
        ) : null}

        <div className="live-guide-preview-actions">
          {isWatching ? (
            <button
              type="button"
              className="live-guide-btn live-guide-btn--primary"
              data-testid="live-guide-preview-back"
              onClick={onBackFullscreen}
            >
              ▶ Back to fullscreen
            </button>
          ) : (
            <button
              type="button"
              className="live-guide-btn live-guide-btn--primary"
              data-testid="live-guide-preview-watch"
              onClick={onWatch}
              disabled={!ch?.id}
            >
              {isFuture ? "Tune" : "▶ Watch"}
            </button>
          )}
          {digIn ? (
            <TitleDetailLink
              item={digIn}
              className="live-guide-btn live-guide-btn--ghost"
              onClick={() => onDetails?.()}
            >
              Details
            </TitleDetailLink>
          ) : (
            <button
              type="button"
              className="live-guide-btn live-guide-btn--ghost"
              data-testid="live-guide-preview-details"
              onClick={onDetails}
              disabled={!prog || prog.isFlex || prog.is_flex}
            >
              Details
            </button>
          )}
          <LiveTuneShare channelId={ch?.id} channelName={ch?.name || ""} iconOnly />
        </div>
      </div>
    </header>
  );
}
