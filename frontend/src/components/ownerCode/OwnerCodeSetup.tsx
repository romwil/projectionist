import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { renderSVG } from "uqr";
import { formatApiError } from "../../api/client";
import {
  checkOwnerCodeSetup,
  finishOwnerCodeSetup,
  startOwnerCodeSetup,
  type OwnerCodeStatus,
} from "../../api/ownerCode";
import { useFocusTrap } from "../../hooks/useFocusTrap";
import { recoveryFile, spacedKey } from "../../lib/ownerCode";
import Button from "../Button";
import CodeDigits from "./CodeDigits";

/**
 * Add an owner code, in three steps (design/boards AuthOwnerCodeSetupV3). Nothing
 * changes on the account until the last button, so closing it is always safe.
 */
export default function OwnerCodeSetup({
  replacing,
  onClose,
  onDone,
}: {
  /** A code is already in use, so the current one comes first. */
  replacing: boolean;
  onClose: () => void;
  onDone: (status: OwnerCodeStatus) => void;
}) {
  const [key, setKey] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [current, setCurrent] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const dialog = useFocusTrap<HTMLDivElement>({ open: true, onClose });

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (failure: unknown) {
      setError(formatApiError(failure));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!replacing) void run(async () => setKey(await startOwnerCodeSetup()));
  }, [replacing]);

  const qr = useMemo(() => (key ? renderSVG(key.otpauth_uri, { ecc: "M", border: 2 }) : ""), [key]);

  function check(value: string) {
    void run(async () => {
      try {
        setRecovery((await checkOwnerCodeSetup(value)).recovery_codes);
      } catch (failure) {
        setCode("");
        throw failure;
      }
    });
  }

  function download() {
    const file = new Blob([recoveryFile(recovery, window.location.host)], { type: "text/plain" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = "projectionist-recovery-codes.txt";
    link.click();
    URL.revokeObjectURL(link.href);
  }

  const matched = recovery.length > 0;
  return createPortal(
    <div className="oc-scrim">
      <div
        className="oc-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby="owner-code-setup-title"
        tabIndex={-1}
        ref={dialog}
        data-testid="owner-code-setup"
      >
        <div className="oc-sheet-head">
          <h2 className="oc-title" id="owner-code-setup-title">
            {replacing ? "Replace your owner code" : "Add an owner code"}
          </h2>
          <button type="button" className="oc-close" aria-label="Close" onClick={onClose}>
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>
        <p className="oc-lead">
          Three steps, about a minute. You’ll need an authenticator app on your phone (Passwords,
          1Password, Google Authenticator…).
        </p>
        {error ? (
          <p className="oc-error" role="alert" data-testid="owner-code-setup-error">
            {error}
          </p>
        ) : null}

        {replacing && !key ? (
          <form
            className="oc-current"
            onSubmit={(event) => {
              event.preventDefault();
              void run(async () => {
                setKey(await startOwnerCodeSetup(current.trim()));
              });
            }}
          >
            <label className="oc-field">
              <span>Your current code, or a recovery code</span>
              <input
                type="text"
                autoComplete="one-time-code"
                spellCheck={false}
                value={current}
                disabled={busy}
                data-testid="owner-code-current"
                onChange={(event) => setCurrent(event.target.value)}
              />
            </label>
            <Button variant="primary" type="submit" disabled={busy || !current.trim()}>
              Continue
            </Button>
          </form>
        ) : (
          <div className="oc-steps">
            <section>
              <h3 className="oc-label">1 · Scan</h3>
              {/* Drawn here by uqr from the key. Nothing is sent anywhere. */}
              <div
                className="oc-qr"
                role="img"
                aria-label="QR code for your authenticator app"
                dangerouslySetInnerHTML={{ __html: qr }}
              />
              <p className="oc-note">
                Can’t scan?{" "}
                <button type="button" className="oc-link" onClick={() => setShowKey((on) => !on)}>
                  {showKey ? "Hide the key" : "Show the key"}
                </button>
              </p>
              {showKey && key ? (
                <p className="oc-mono oc-key" data-testid="owner-code-key">
                  {spacedKey(key.secret)}
                </p>
              ) : null}
            </section>
            <section>
              <h3 className="oc-label">2 · Check</h3>
              <p className="oc-note">Type the code your app shows.</p>
              {matched ? (
                <p className="oc-match" role="status" data-testid="owner-code-matches">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    check_circle
                  </span>
                  It matches
                </p>
              ) : (
                <CodeDigits
                  id="owner-code-check"
                  label="Code from your app"
                  value={code}
                  disabled={busy || !key}
                  invalid={Boolean(error)}
                  testId="owner-code-check"
                  onChange={setCode}
                  onFull={check}
                />
              )}
            </section>
            <section>
              <h3 className="oc-label">3 · Keep these somewhere safe</h3>
              {matched ? (
                <>
                  <p className="oc-note">Each works once, if you lose your phone.</p>
                  <ul className="oc-codes oc-mono" data-testid="owner-code-recovery-codes">
                    {recovery.map((entry) => (
                      <li key={entry}>{entry}</li>
                    ))}
                  </ul>
                  <div className="oc-actions">
                    <Button variant="neutral" onClick={download}>
                      Download
                    </Button>
                    <Button variant="neutral" onClick={() => window.print()}>
                      Print
                    </Button>
                  </div>
                </>
              ) : (
                <p className="oc-note">Your recovery codes show here once the code matches.</p>
              )}
            </section>
          </div>
        )}

        <div className="oc-actions oc-sheet-foot">
          <Button variant="neutral" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            disabled={busy || !matched}
            data-testid="owner-code-turn-on"
            onClick={() => void run(async () => onDone(await finishOwnerCodeSetup()))}
          >
            Turn on owner code
          </Button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
