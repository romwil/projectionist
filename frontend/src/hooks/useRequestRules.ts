import { useEffect, useState } from "react";
import { getMyRequestRules } from "../api/client";
import { remainingCopy } from "../lib/requestRules";

export type RequestRulesState = {
  remainingCopy: string;
  ownerName: string;
  heldTitles: string[];
};

const EMPTY: RequestRulesState = { remainingCopy: "", ownerName: "the owner", heldTitles: [] };

export function useRequestRules(enabled: boolean) {
  const [state, setState] = useState<RequestRulesState>(EMPTY);

  useEffect(() => {
    if (!enabled) {
      return undefined;
    }
    let cancelled = false;
    getMyRequestRules()
      .then((payload) => {
        if (cancelled) return;
        const held = Array.isArray(payload?.held) ? payload.held : [];
        setState({
          remainingCopy: remainingCopy(payload) || String(payload?.remaining_copy || ""),
          ownerName: String(payload?.owner_name || "the owner"),
          heldTitles: held.map((row: { title?: string }) => String(row?.title || "")).filter(Boolean),
        });
      })
      .catch(() => {
        if (!cancelled) setState(EMPTY);
      });
    return () => {
      cancelled = true;
    };
  }, [enabled]);

  return enabled ? state : EMPTY;
}
