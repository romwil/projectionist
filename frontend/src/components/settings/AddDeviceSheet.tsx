import { useEffect, useMemo, useState } from "react";
import { renderSVG } from "uqr";
import { issueDeviceSetup } from "../../api/client";
import { ActionError } from "../states";

type SetupIssue = {
  token?: string;
  link?: string;
  expires_in?: number;
};

function remainingLabel(seconds: number) {
  const safe = Math.max(0, seconds);
  const minutes = Math.floor(safe / 60);
  const rest = String(safe % 60).padStart(2, "0");
  return `${minutes}:${rest}`;
}

/** Add a device: QR and link. The token is in the fragment and is not a key. */
export default function AddDeviceSheet({ onClose }: { onClose: () => void }) {
  const [issue, setIssue] = useState<SetupIssue | null>(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [left, setLeft] = useState(0);
  const link = String(issue?.link || "");
  const qrSvg = useMemo(() => {
    if (!link) return "";
    try {
      return renderSVG(link, { ecc: "H", border: 4 });
    } catch {
      return "";
    }
  }, [link]);

  function load() {
    setError("");
    issueDeviceSetup()
      .then((body) => {
        setIssue(body as SetupIssue);
        setLeft(Number((body as SetupIssue).expires_in || 600));
      })
      .catch((caught: unknown) => {
        setIssue(null);
        setError(
          caught instanceof Error && caught.message
            ? caught.message
            : "Could not make a setup link. Try again.",
        );
      });
  }

  useEffect(() => {
    load();
  }, []);

  useEffect(() => {
    if (!left) return;
    const timer = window.setInterval(() => setLeft((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearInterval(timer);
  }, [left]);

  return (
    <div className="add-device-backdrop" data-testid="add-device-sheet">
      <div className="add-device-sheet" role="dialog" aria-labelledby="add-device-title">
        <div className="add-device-head">
          <h2 id="add-device-title">Add a device</h2>
          <button type="button" className="ghost" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="add-device-lede">Set up your phone, a Mac or a TV without typing anything.</p>
        {error ? <ActionError message={error} testId="add-device-setup" /> : null}
        <div className="add-device-body">
          {qrSvg ? (
            <div
              className="add-device-qr"
              data-testid="add-device-qr"
              dangerouslySetInnerHTML={{ __html: qrSvg }}
              role="img"
              aria-label="QR code for adding a device"
            />
          ) : null}
          <div className="add-device-copy">
            <p className="add-device-kicker">On the new device</p>
            <ol>
              <li>Open the Projectionist app.</li>
              <li>Scan this, or paste the link on a Mac.</li>
              <li>Sign in once.</li>
            </ol>
            <code className="add-device-link" data-testid="add-device-link">
              {link || "Making a link…"}
            </code>
            <div className="add-device-actions">
              <button
                type="button"
                className="primary"
                data-testid="add-device-copy"
                disabled={!link}
                onClick={async () => {
                  try {
                    await navigator.clipboard.writeText(link);
                    setCopied(true);
                    window.setTimeout(() => setCopied(false), 2000);
                  } catch {
                    setError("Could not copy the link. Select it and copy it yourself.");
                  }
                }}
              >
                {copied ? "Copied" : "Copy link"}
              </button>
              <button type="button" className="ghost" data-testid="add-device-new" onClick={load}>
                New code
              </button>
              <span className="add-device-ttl" data-testid="add-device-ttl">
                works for {remainingLabel(left)} · once
              </span>
            </div>
            <p className="add-device-note">
              This only tells the device where your household is. It doesn’t sign anyone in, and it
              stops working after one use or ten minutes.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
