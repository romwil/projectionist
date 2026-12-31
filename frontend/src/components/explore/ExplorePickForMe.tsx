import { useState } from "react";
import { getLibraryQuickPick } from "../../api/client";
import {
  PICK_MOODS,
  PICK_RUNTIMES,
  type PickMood,
  type PickRuntime,
} from "../../lib/memberTouches";
import { ActionError, InlineBusy } from "../states";

type ExplorePickForMeProps = {
  onPick: (item: Record<string, unknown>, why: string) => void;
};

export default function ExplorePickForMe({ onPick }: ExplorePickForMeProps) {
  const [runtime, setRuntime] = useState<PickRuntime>("any");
  const [mood, setMood] = useState<PickMood>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function pick() {
    setBusy(true);
    setError("");
    try {
      const payload = await getLibraryQuickPick({ runtime, mood });
      const item = payload?.item;
      if (!item || typeof item !== "object") {
        setError(String(payload?.why || "Nothing unwatched matches those chips."));
        return;
      }
      onPick(item as Record<string, unknown>, String(payload?.why || "").trim());
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : "Could not pick a title.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ex-pick" data-testid="ex-pick-for-me" aria-labelledby="ex-pick-heading">
      <div className="ex-pick-head">
        <h2 id="ex-pick-heading">Not sure? Pick for me</h2>
        <p>Mood is only for this pick. It does not change taste.</p>
      </div>
      <div className="ex-pick-chips" role="group" aria-label="How long">
        {PICK_RUNTIMES.map((row) => (
          <button
            key={row.id}
            type="button"
            className={runtime === row.id ? "ex-pick-chip is-on" : "ex-pick-chip"}
            aria-pressed={runtime === row.id}
            data-testid={`ex-pick-runtime-${row.id}`}
            onClick={() => setRuntime(row.id)}
          >
            {row.label}
          </button>
        ))}
      </div>
      <div className="ex-pick-chips" role="group" aria-label="Mood">
        {PICK_MOODS.map((row) => (
          <button
            key={row.id}
            type="button"
            className={mood === row.id ? "ex-pick-chip is-on" : "ex-pick-chip"}
            aria-pressed={mood === row.id}
            data-testid={`ex-pick-mood-${row.id}`}
            onClick={() => setMood((current) => (current === row.id ? "" : row.id))}
          >
            {row.label}
          </button>
        ))}
      </div>
      <div className="ex-pick-actions">
        <button
          type="button"
          className="ex-pick-go"
          data-testid="ex-pick-go"
          disabled={busy}
          onClick={() => void pick()}
        >
          Pick for me
        </button>
        {busy ? <InlineBusy label="Picking…" testId="ex-pick-busy" /> : null}
      </div>
      {error ? <ActionError message={error} /> : null}
    </section>
  );
}
