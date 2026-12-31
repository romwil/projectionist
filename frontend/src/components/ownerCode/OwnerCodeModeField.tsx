import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { formatApiError } from "../../api/client";
import {
  getOwnerCode,
  setOwnerCodeMode,
  type OwnerCodeMode,
  type OwnerCodeStatus,
} from "../../api/ownerCode";
import { setOwnerCodeReminder } from "../../hooks/useOwnerCodeReminder";
import { ActionError } from "../states";
import Button from "../Button";

const MODES: OwnerCodeMode[] = ["off", "ask", "require"];

/**
 * When Plex and SSO sign-ins ask an owner for their code, on Admin → People → Sign-in.
 * It saves on its own route, because changing it takes the owner's code.
 */
export default function OwnerCodeModeField() {
  const [status, setStatus] = useState<OwnerCodeStatus | null>(null);
  const [wanted, setWanted] = useState<OwnerCodeMode>("off");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    getOwnerCode()
      .then((found) => {
        if (!live) return;
        setStatus(found);
        setWanted(found.mode);
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  if (!status?.available) return null;
  const changed = wanted !== status.mode;
  const needsOwn = !status.set_up && (wanted === "require" || status.mode !== "off");
  const lowers = MODES.indexOf(wanted) < MODES.indexOf(status.mode);
  const tooNew = lowers && status.can_lower_at ? new Date(status.can_lower_at * 1000) : null;

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const next = await setOwnerCodeMode(wanted, code.trim() || undefined);
      setStatus(next);
      setOwnerCodeReminder(next.remind);
    } catch (failure: unknown) {
      setError(formatApiError(failure));
    } finally {
      setCode("");
      setBusy(false);
    }
  }

  return (
    <form className="oc-mode" onSubmit={save} data-testid="owner-code-mode">
      <div className="service-fields">
        <label>
          <span>Owner code after Plex or SSO</span>
          <select
            value={wanted}
            disabled={busy}
            data-testid="owner-code-mode-select"
            onChange={(event) => {
              setError("");
              setWanted(event.target.value as OwnerCodeMode);
            }}
          >
            <option value="off">Off</option>
            <option value="ask">Owners who have one</option>
            <option value="require">Every owner</option>
          </select>
        </label>
        {changed && status.set_up && !tooNew ? (
          <label>
            <span>Your owner code</span>
            <input
              type="text"
              autoComplete="one-time-code"
              spellCheck={false}
              value={code}
              disabled={busy}
              data-testid="owner-code-mode-code"
              onChange={(event) => setCode(event.target.value)}
            />
          </label>
        ) : null}
      </div>
      <p className="wizard-note field-help">
        Also asked when an owner lets another browser or TV sign in. With <b>Every owner</b>, an
        owner without a code can only sign in from home.{" "}
        {needsOwn ? "Set up your own code first: " : "Your own code is under "}
        <Link to="/settings/devices">Sign-in & devices</Link>.
      </p>
      {tooNew ? (
        <p className="wizard-note field-help" data-testid="owner-code-mode-wait">
          Your code is new. You can turn this down from{" "}
          {tooNew.toLocaleString([], { weekday: "long", hour: "numeric", minute: "2-digit" })}.
        </p>
      ) : null}
      <ActionError message={error} testId="owner-code-mode-problem" />
      {changed ? (
        <Button
          variant="primary"
          type="submit"
          disabled={busy || needsOwn || Boolean(tooNew) || (status.set_up && !code.trim())}
          data-testid="owner-code-mode-save"
        >
          {busy ? "Saving…" : "Save"}
        </Button>
      ) : null}
    </form>
  );
}
