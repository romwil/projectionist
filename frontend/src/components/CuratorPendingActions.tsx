import { useState } from "react";
import { confirmAction } from "../api/client";
import { formatApiError } from "../lib/apiError";
import {
  normalizePendingTokens,
  tokenConfirmButtonLabel,
  tokenConfirmFailureMessage,
  tokenConfirmSuccessMessage,
} from "../lib/addActions";
import { toast } from "../lib/toast";

type PendingEntry = { token: string; action: string };

type Props = {
  /** `pending_tokens` from the curator's reply: proposals waiting on the member. */
  tokens: unknown;
  disabled?: boolean;
};

/**
 * The Confirm card under a curator reply that proposed something (a Plex
 * collection, an add to Radarr/Sonarr, a removal). The curator can't act
 * until the member confirms here.
 */
export default function CuratorPendingActions({ tokens, disabled = false }: Props) {
  const entries = normalizePendingTokens(tokens) as PendingEntry[];
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [result, setResult] = useState("");

  if (entries.length === 0) return null;

  async function settle(confirmed: boolean) {
    setState("busy");
    let ok = 0;
    const failures: string[] = [];
    for (const entry of entries) {
      try {
        await confirmAction(entry.token, confirmed);
        ok += 1;
      } catch (error) {
        failures.push(formatApiError(error));
      }
    }
    let message: string;
    if (!confirmed) {
      message = "Skipped. Nothing was changed.";
    } else if (ok === entries.length) {
      message = tokenConfirmSuccessMessage(ok, entries);
    } else if (ok > 0) {
      message = `Confirmed ${ok} of ${entries.length}. ${failures.length} failed.`;
    } else {
      message = failures[0] || tokenConfirmFailureMessage(entries);
    }
    setResult(message);
    setState("done");
    toast({ tone: confirmed && ok < entries.length ? "error" : "success", text: message });
  }

  return (
    <div className="curator-pending" data-testid="curator-pending-actions">
      {state === "done" ? (
        <p className="curator-pending-result" data-testid="curator-pending-result" role="status">
          {result}
        </p>
      ) : (
        <>
          <p className="curator-pending-copy">
            {entries.length === 1
              ? "Your curator is waiting for your go-ahead."
              : `Your curator proposed ${entries.length} changes.`}
          </p>
          <div className="curator-pending-buttons">
            <button
              type="button"
              className="curator-pending-confirm"
              data-testid="curator-pending-confirm"
              disabled={disabled || state === "busy"}
              onClick={() => void settle(true)}
            >
              {state === "busy" ? "Working…" : tokenConfirmButtonLabel(entries.length, entries)}
            </button>
            <button
              type="button"
              className="curator-pending-skip"
              data-testid="curator-pending-skip"
              disabled={disabled || state === "busy"}
              onClick={() => void settle(false)}
            >
              Not now
            </button>
          </div>
        </>
      )}
    </div>
  );
}
