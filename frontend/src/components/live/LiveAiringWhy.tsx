import { useEffect, useState } from "react";
import { getAiringWhy } from "../../api/liveStudio";
/** Live Studio: the scheduler's reason it's on, which the Curator can expand ("Airing because …"). */
export default function LiveAiringWhy({
  channelId,
  airingId,
  why,
}: {
  channelId: string;
  airingId: string;
  why: string;
}) {
  const [because, setBecause] = useState<string | null>(null);
  const [state, setState] = useState<"idle" | "asking" | "failed">("idle");
  useEffect(() => {
    setBecause(null);
    setState("idle");
  }, [channelId, airingId]);
  async function ask() {
    setState("asking");
    try {
      const out = await getAiringWhy(channelId, airingId);
      setBecause(out.because);
      setState("idle");
    } catch {
      setState("failed");
    }
  }
  return (
    <div className="live-program-why live-program-why--sheet" data-testid="live-program-sheet-why">
      <span className="material-symbols-outlined" aria-hidden="true">
        auto_awesome
      </span>
      {because ? (
        <p className="live-program-why-because" data-testid="live-program-sheet-because">
          {because}
        </p>
      ) : (
        <>
          <span>{why}</span>
          {airingId && channelId ? (
            <button
              type="button"
              className="live-program-why-ask"
              data-testid="live-program-sheet-ask-why"
              disabled={state === "asking"}
              onClick={() => void ask()}
            >
              {state === "asking" ? "Asking…" : state === "failed" ? "Try again" : "Why?"}
            </button>
          ) : null}
        </>
      )}
    </div>
  );
}
