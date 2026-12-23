import { useEffect, type MouseEvent, type ReactElement, type ReactNode } from "react";
import { createPortal } from "react-dom";
import TitleDetailLink from "../TitleDetailLink";
import { formatGuideProgramTimeRange, isFutureGuideProgram } from "../../lib/liveChannels.js";
import { guideThemeLine } from "../../lib/liveGuideUx.js";
import {
  buildProgramHoverModel,
  formatProgramEpisodeLabel,
  programDigInItem,
  programTitle,
} from "../../lib/liveProgramDetail.js";
import LiveTuneShare from "./LiveTuneShare";
import LiveAiringWhy from "./LiveAiringWhy";

export type LiveProgramSheetProps = {
  open?: boolean;
  channel?: Record<string, unknown> | null;
  program?: Record<string, unknown> | null;
  onClose?: () => void;
  onWatch?: () => void;
};

const TitleLink = TitleDetailLink as unknown as (props: {
  item: Record<string, unknown>;
  className?: string;
  onClick?: (event: MouseEvent<HTMLAnchorElement>) => void;
  children?: ReactNode;
}) => ReactElement | null;

/**
 * Bottom sheet for program details — compact layouts open it on tap;
 * wide layouts open via `i` / long-press.
 */
export default function LiveProgramSheet({
  open = false,
  channel = null,
  program = null,
  onClose,
  onWatch,
}: LiveProgramSheetProps) {
  useEffect(() => {
    if (!open) return undefined;
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose?.();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open || typeof document === "undefined") return null;

  const model = program ? buildProgramHoverModel(program, { kind: "guide" }) : null;
  const digIn = program ? programDigInItem(program) : null;
  const title = programTitle(program) || String(program?.title || "").trim() || "Program";
  const year = Number(program?.year);
  const yearLabel = Number.isFinite(year) && year > 1000 ? String(year) : "";
  const episode = formatProgramEpisodeLabel(program);
  const overview = String(program?.overview || program?.summary || model?.overview || "").trim();
  const art = String(
    program?.art_url || program?.backdrop_url || program?.poster_url || "",
  ).trim();
  const theme = guideThemeLine(channel);
  const timeRange = formatGuideProgramTimeRange(program);
  const isFuture = isFutureGuideProgram(program);

  return createPortal(
    <div
      className="live-program-sheet-root"
      data-testid="live-program-sheet"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <button
        type="button"
        className="live-program-sheet-backdrop"
        aria-label="Close"
        onClick={onClose}
      />
      <div className="live-program-sheet">
        <span className="live-program-sheet-handle" aria-hidden="true" />
        <div className="live-program-sheet-art">
          {art ? <img src={art} alt="" /> : <span className="live-guide-preview-art-empty" aria-hidden="true" />}
          <span className="live-program-sheet-chip">
            {channel?.number != null ? `${channel.number} · ` : ""}
            {String(channel?.name || "Channel")}
          </span>
        </div>
        <h2 className="live-program-sheet-title">
          {title}
          {yearLabel ? <span className="live-guide-preview-year"> ({yearLabel})</span> : null}
        </h2>
        <p className="live-program-sheet-meta" data-testid="live-program-sheet-time">
          {[episode, timeRange].filter(Boolean).join(" · ")}
        </p>
        {overview ? <p className="live-program-sheet-synopsis">{overview}</p> : null}
        {model?.why ? (
          <LiveAiringWhy
            channelId={String(channel?.id || "")}
            airingId={String(program?.airing_id || "")}
            why={model.why}
          />
        ) : null}
        {theme ? <p className="live-program-sheet-theme">{theme}</p> : null}
        <div className="live-program-sheet-actions">
          <button
            type="button"
            className="live-guide-btn live-guide-btn--primary"
            data-testid="live-program-sheet-watch"
            onClick={onWatch}
          >
            {isFuture ? "Tune" : "▶ Watch"}
          </button>
          {digIn ? (
            <TitleLink item={digIn} className="live-guide-btn live-guide-btn--ghost">
              Title details
            </TitleLink>
          ) : null}
          <LiveTuneShare
            channelId={String(channel?.id || "")}
            channelName={String(channel?.name || "")}
            iconOnly
          />
        </div>
      </div>
    </div>,
    document.body,
  );
}
