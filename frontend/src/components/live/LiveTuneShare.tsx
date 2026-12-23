import { useMemo, useState } from "react";
import { renderSVG } from "uqr";
import { liveTuneAbsoluteUrl } from "../../lib/liveTuneLink.js";

export type LiveTuneShareProps = {
  channelId?: string | number | null;
  channelName?: string;
  /** Icon-only share control (R2) — never a labelled full-width button. */
  iconOnly?: boolean;
};

/**
 * Share the focused channel: local QR (MIT uqr, no network) + Copy link.
 * Payload is `/live/watch?channel=<id>` — never a session token.
 */
export default function LiveTuneShare({
  channelId,
  channelName = "",
  iconOnly = true,
}: LiveTuneShareProps) {
  const [copied, setCopied] = useState(false);
  const [open, setOpen] = useState(false);
  const url = useMemo(() => liveTuneAbsoluteUrl(channelId as string), [channelId]);
  const qrSvg = useMemo(() => {
    if (!url) return "";
    try {
      return renderSVG(url, { ecc: "M", border: 2 });
    } catch {
      return "";
    }
  }, [url]);

  if (!channelId || !url) return null;

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className={`live-tune-share${iconOnly ? " live-tune-share--icon" : ""}`} data-testid="live-tune-share">
      <button
        type="button"
        className="live-chrome-icon-btn"
        data-testid="live-tune-share-toggle"
        aria-label="Share"
        data-tooltip="Share"
        title="Share"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          share
        </span>
      </button>
      {open ? (
        <div className="live-tune-share-popover" data-testid="live-tune-share-popover">
          <p className="live-tune-share-lede">
            {channelName || "This channel"} — scan or copy to open on another screen.
          </p>
          <code className="live-tune-share-url" data-testid="live-tune-share-url">
            {url}
          </code>
          {qrSvg ? (
            <div
              className="live-tune-share-qr"
              data-testid="live-tune-share-qr"
              // Local SVG from uqr — URL is escaped by the encoder; no HTML from the network.
              dangerouslySetInnerHTML={{ __html: qrSvg }}
              role="img"
              aria-label="QR code for this channel"
            />
          ) : null}
          <button
            type="button"
            className="primary"
            data-testid="live-tune-share-copy"
            onClick={copyLink}
          >
            {copied ? "Copied" : "Copy link"}
          </button>
        </div>
      ) : null}
    </div>
  );
}
