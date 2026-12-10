import { useEffect, useRef } from "react";
import { buildOsdModel, channelNumberLabel } from "../../lib/liveChannels.js";

export type TunersBusyDetail = {
  /** The channel that couldn't get a tuner. */
  channelId: string;
  onNow: string[];
  watching?: Record<string, number>;
};

type Props = {
  detail: TunersBusyDetail;
  channels: any[];
  onJoin: (channelId: string) => void;
  onClose: () => void;
};

/** `Both antenna tuners are in use` (three or more: `All 3 antenna tuners are in use`). */
export function tunersBusyTitle(onNowCount: number): string {
  return onNowCount >= 3 ? `All ${onNowCount} antenna tuners are in use` : "Both antenna tuners are in use";
}

/**
 * design/boards/live-antenna/phone-tuners-busy: a bottom sheet on phones, a centred dialog
 * (SysDialog pattern) on iPad and desktop. Join a channel that's already on, without a tuner.
 */
export default function LiveTunersBusy({ detail, channels, onJoin, onClose }: Props) {
  const firstJoin = useRef<HTMLButtonElement | null>(null);
  const byId = new Map((channels || []).map((channel: any) => [String(channel?.id), channel]));
  const wanted = byId.get(detail.channelId);
  const wantedLabel = channelNumberLabel(wanted) || wanted?.name || "This channel";

  useEffect(() => {
    firstJoin.current?.focus();
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="live-busy-layer">
      <div className="live-busy-scrim" onClick={onClose} aria-hidden="true" />
      <div
        className="live-busy-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="live-busy-title"
        data-testid="live-tuners-busy"
      >
        <span className="live-busy-handle" aria-hidden="true" />
        <h2 id="live-busy-title">{tunersBusyTitle(detail.onNow.length)}</h2>
        <p>
          {detail.onNow.length
            ? `${wantedLabel} needs a free tuner. You can join a channel that's already on, without one:`
            : `${wantedLabel} needs a free tuner. Try again when one frees up.`}
        </p>
        {detail.onNow.map((channelId, index) => {
          const channel = byId.get(channelId);
          const osd = channel ? buildOsdModel(channel) : null;
          const count = Number(detail.watching?.[channelId] || 0);
          const sub = [channel?.name, count > 0 ? `${count} watching` : ""].filter(Boolean).join(" · ");
          return (
            <div className="live-busy-row" key={channelId}>
              <span className="live-busy-no">
                <span className="material-symbols-outlined" aria-hidden="true">
                  settings_input_antenna
                </span>
                {channelNumberLabel(channel) || "—"}
              </span>
              <span className="live-busy-tx">
                <b>{osd?.title || channel?.name || "Antenna channel"}</b>
                {sub ? <span>{sub}</span> : null}
              </span>
              <button
                type="button"
                ref={index === 0 ? firstJoin : undefined}
                className="live-busy-join"
                data-testid="live-tuners-busy-join"
                aria-label={`Join ${channelNumberLabel(channel) || ""} ${channel?.name || ""}`.replace(/\s+/g, " ").trim()}
                onClick={() => onJoin(channelId)}
              >
                Join
              </button>
            </div>
          );
        })}
        <button type="button" className="live-busy-back" onClick={onClose}>
          Back to the guide
        </button>
      </div>
    </div>
  );
}
