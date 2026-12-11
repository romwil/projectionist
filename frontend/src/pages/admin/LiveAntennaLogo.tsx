import { useRef, useState } from "react";
import { patchAntennaChannels, uploadAntennaLogo } from "../../api/client";
import { antennaLogoInitials, type AntennaChannel } from "../../lib/liveAntennaAdmin";

/**
 * Channel logo in the lineup editor: the cached logo (or an initials tile) that
 * opens a small editor to upload one, use a link, or go back to none. A scan
 * never replaces a logo set here.
 */
export default function LiveAntennaLogo({
  channel,
  onSaved,
  onError,
}: {
  channel: AntennaChannel;
  onSaved: () => void;
  onError: (message: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [link, setLink] = useState("");
  const [working, setWorking] = useState(false);
  const [broken, setBroken] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const src = channel.logo_src && !broken ? channel.logo_src : "";

  async function run(action: () => Promise<unknown>) {
    setWorking(true);
    try {
      await action();
      setOpen(false);
      setBroken(false);
      onSaved();
    } catch (err) {
      const detail = (err as { body?: { detail?: unknown } })?.body?.detail;
      onError(typeof detail === "string" ? detail : "The logo didn't save.");
    } finally {
      setWorking(false);
    }
  }

  return (
    <span className="ant-logo-wrap">
      <button
        type="button"
        className="ant-logo"
        aria-label={`Logo for ${channel.display_number}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        data-testid="admin-antenna-logo"
        onClick={() => {
          setLink(channel.logo_uploaded ? "" : String(channel.logo_url || ""));
          setOpen(!open);
        }}
      >
        {src ? (
          <img src={src} alt="" loading="lazy" onError={() => setBroken(true)} />
        ) : (
          <span aria-hidden="true">{antennaLogoInitials(channel)}</span>
        )}
      </button>
      {open ? (
        <span className="ant-logo-pop" role="dialog" aria-label={`Logo for ${channel.display_number}`}>
          <input
            ref={fileRef}
            type="file"
            accept="image/png,image/jpeg,image/gif,image/webp"
            hidden
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) run(() => uploadAntennaLogo(channel.id, file));
            }}
          />
          <button type="button" className="kit-btn--ghost ant-sm" disabled={working} onClick={() => fileRef.current?.click()}>
            Upload an image
          </button>
          <label>
            Or a link
            <input
              className="lls-inp"
              value={link}
              placeholder="http://192.168.1.30/logo.png"
              onChange={(event) => setLink(event.target.value)}
            />
          </label>
          <span className="ant-logo-actions">
            <button
              type="button"
              className="kit-btn--primary ant-sm"
              disabled={working || !link.trim()}
              onClick={() => run(() => patchAntennaChannels([{ id: channel.id, logo_url: link.trim() }]))}
            >
              Save
            </button>
            {channel.logo_url ? (
              <button
                type="button"
                className="kit-btn--ghost ant-sm"
                disabled={working}
                onClick={() => run(() => patchAntennaChannels([{ id: channel.id, logo_url: "" }]))}
              >
                Remove
              </button>
            ) : null}
            <button type="button" className="kit-btn--ghost ant-sm" onClick={() => setOpen(false)}>
              Cancel
            </button>
          </span>
          <span className="lls-muted">PNG, JPEG, GIF or WebP, up to 512 KB. Links must be on your home network.</span>
        </span>
      ) : null}
    </span>
  );
}
