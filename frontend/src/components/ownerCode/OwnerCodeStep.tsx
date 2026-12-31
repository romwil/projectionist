import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../../api/client";
import {
  finishOwnerCodeStep,
  leaveOwnerCodeStep,
  type OwnerCodeStep as Step,
} from "../../api/ownerCode";
import type { ApiError } from "../../api/types";
import { signedInWith } from "../../lib/ownerCode";
import BrandLamp from "../BrandLamp";
import CodeDigits from "./CodeDigits";

/**
 * Step 2 of an owner's sign-in (design/boards AuthOwnerCodeV3, AuthPhoneV3).
 * The sign-in page shows this in place of itself while Plex or SSO waits for the code.
 */
export default function OwnerCodeStep({
  step,
  onDone,
  onLeave,
}: {
  step: Step;
  onDone: () => void;
  /** Back to the sign-in page, with a reason when it wasn't the person's choice. */
  onLeave: (reason?: string) => void;
}) {
  const [recovery, setRecovery] = useState(!step.set_up);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const field = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!busy) field.current?.focus();
  }, [recovery, busy]);

  async function send(value: string) {
    if (busy || !value.trim()) return;
    setBusy(true);
    setError("");
    try {
      await finishOwnerCodeStep(value.trim());
      onDone();
    } catch (failure: unknown) {
      if ((failure as ApiError)?.status === 410) {
        onLeave(formatApiError(failure));
        return;
      }
      setCode("");
      setError(formatApiError(failure));
      setBusy(false);
    }
  }

  async function leave() {
    setBusy(true);
    // The step runs out by itself if this doesn't get through.
    await leaveOwnerCodeStep().catch(() => {});
    onLeave();
  }

  const provider = signedInWith(step.method);
  const ready = recovery ? Boolean(code.trim()) : code.length === 6;
  return (
    <main id="main" tabIndex={-1} className="oc-stage" data-testid="owner-code-step">
      <p className="oc-brand">
        <BrandLamp pulse={error ? "error" : "idle"} /> Projectionist
      </p>
      <form
        className="oc-panel"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          void send(code);
        }}
      >
        <p className="oc-label">Owner sign-in · step 2 of 2</p>
        <h1 className="oc-title">
          {step.set_up ? "Your code, please" : "Sign in from home first"}
        </h1>
        <p className="oc-lead">
          Signed in with {provider} as <strong>{step.name}</strong>.{" "}
          {step.set_up
            ? "Because you run this household, enter the 6-digit code from your authenticator app."
            : "This household asks owners for a code, and yours isn’t set up yet. Sign in on your home network and add one, or use a one-time code made on the server."}
        </p>
        {error ? (
          <p className="oc-error" role="alert" data-testid="owner-code-error">
            {error}
          </p>
        ) : null}
        {recovery ? (
          <label className="oc-field">
            <span>
              {step.set_up ? "Recovery code, or one made on the server" : "One-time code"}
            </span>
            <input
              ref={field}
              type="text"
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              value={code}
              disabled={busy}
              data-testid="owner-code-recovery"
              onChange={(event) => setCode(event.target.value)}
            />
          </label>
        ) : (
          <CodeDigits
            ref={field}
            id="owner-code"
            label="6-digit code"
            value={code}
            disabled={busy}
            invalid={Boolean(error)}
            testId="owner-code-input"
            onChange={setCode}
            onFull={(value) => void send(value)}
          />
        )}
        <button
          type="submit"
          className="au-btn au-btn--primary"
          disabled={busy || !ready}
          data-testid="owner-code-continue"
        >
          {busy ? "Checking…" : "Continue"}
        </button>
        <div className="oc-links">
          {step.set_up ? (
            <button
              type="button"
              className="oc-link"
              disabled={busy}
              data-testid="owner-code-swap"
              onClick={() => {
                setCode("");
                setError("");
                setRecovery((on) => !on);
              }}
            >
              {recovery ? "Use my authenticator app" : "Use a recovery code"}
            </button>
          ) : (
            <span />
          )}
          <button
            type="button"
            className="oc-link"
            disabled={busy}
            data-testid="owner-code-leave"
            onClick={() => void leave()}
          >
            Not you? Sign out
          </button>
        </div>
        <p className="oc-note">
          Lost your phone and your recovery codes? The reset command on the server gets you back in
          (<Link to="/help">Help</Link> · Owner code).
        </p>
      </form>
    </main>
  );
}
