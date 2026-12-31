import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../../api/client";
import { refuseDeviceCode, type DeviceRequest } from "../../api/ownerCode";
import { askedFrom, askedWhat, askedWhen } from "../../lib/ownerCode";
import Button from "../Button";
import CodeDigits from "./CodeDigits";

/**
 * What is asking to sign in, and the choice (design/boards AuthOwnerCodeV3). Used by
 * `/link` for a browser and by Settings → Devices for a TV.
 */
export default function DeviceApproval({
  request,
  name,
  heading: Heading = "h2",
  approve,
  onRefused,
}: {
  request: DeviceRequest;
  /** Whose account the device would get. */
  name: string;
  /** `h1` where this is the whole page. */
  heading?: "h1" | "h2";
  /** Resolves once approved. A rejection is shown here. */
  approve: (ownerCode?: string) => Promise<void>;
  onRefused: () => void;
}) {
  const [recovery, setRecovery] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState<"" | "approve" | "refuse">("");
  const [error, setError] = useState("");
  const outside = request.asked_from === "outside";
  const needsCode = request.needs === "code";
  const ready = !needsCode || (recovery ? Boolean(code.trim()) : code.length === 6);

  async function run(kind: "approve" | "refuse", work: () => Promise<void>) {
    setBusy(kind);
    setError("");
    try {
      await work();
    } catch (failure: unknown) {
      setCode("");
      setError(formatApiError(failure));
      setBusy("");
    }
  }

  return (
    <form
      className="oc-approve"
      data-testid="device-approval"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        if (ready && !busy) void run("approve", () => approve(needsCode ? code.trim() : undefined));
      }}
    >
      <p className="oc-label">Approve a device</p>
      <Heading className="oc-title">Let this device sign in as {name}?</Heading>
      <dl className="oc-facts">
        <div>
          <dt>What</dt>
          <dd data-testid="device-approval-what">{askedWhat(request)}</dd>
        </div>
        <div>
          <dt>Where from</dt>
          <dd data-outside={outside ? "true" : undefined} data-testid="device-approval-where">
            {askedFrom(request)}
          </dd>
        </div>
        <div>
          <dt>When · code</dt>
          <dd>
            {askedWhen(request.asked_at)} · <span className="oc-mono">{request.code}</span>
          </dd>
        </div>
      </dl>
      <p className="oc-warn">
        <strong>Only approve this if you started it.</strong> If someone sent you this link or code,
        choose Not me.
      </p>
      {request.needs === "set_up" ? (
        <p className="oc-lead" data-testid="device-approval-set-up">
          This household asks owners for a code.{" "}
          <Link to="/settings/apple-tv?owner-code=1">Set up yours</Link>, then come back.
        </p>
      ) : null}
      {needsCode ? (
        <div className="oc-owner-code">
          <p className="oc-label">Your owner code</p>
          {recovery ? (
            <label className="oc-field">
              <span>Recovery code</span>
              <input
                type="text"
                autoComplete="off"
                spellCheck={false}
                value={code}
                disabled={Boolean(busy)}
                data-testid="device-approval-recovery"
                onChange={(event) => setCode(event.target.value)}
              />
            </label>
          ) : (
            <CodeDigits
              id="device-owner-code"
              label="Your owner code"
              value={code}
              disabled={Boolean(busy)}
              invalid={Boolean(error)}
              testId="device-approval-code"
              onChange={setCode}
            />
          )}
          <button
            type="button"
            className="oc-link"
            disabled={Boolean(busy)}
            onClick={() => {
              setCode("");
              setRecovery((on) => !on);
            }}
          >
            {recovery ? "Use my authenticator app" : "Use a recovery code"}
          </button>
        </div>
      ) : null}
      {error ? (
        <p className="oc-error" role="alert" data-testid="device-approval-error">
          {error}
        </p>
      ) : null}
      <div className="oc-actions">
        <Button
          variant="primary"
          type="submit"
          disabled={Boolean(busy) || request.needs === "set_up" || !ready}
          data-testid="device-approval-approve"
        >
          {busy === "approve" ? "Approving…" : "Approve"}
        </Button>
        <Button
          variant="neutral"
          disabled={Boolean(busy)}
          data-testid="device-approval-refuse"
          onClick={() =>
            void run("refuse", async () => {
              await refuseDeviceCode(request.code);
              onRefused();
            })
          }
        >
          Not me
        </Button>
      </div>
    </form>
  );
}
