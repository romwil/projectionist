import { useCallback, useEffect, useState } from "react";
import {
  applyStudioSuggestion,
  dismissStudioSuggestion,
  getStudioCurator,
  type StudioCuratorState,
} from "../../../api/liveStudio";
import { toast } from "../../../lib/toast";
import { useStudio } from "./studioContext";

/** Live Studio phase 3 · Look & health: this week's watching and the Curator's weekly tune-up. */
export default function CuratorTuneup() {
  const { channel, reload } = useStudio();
  const [state, setState] = useState<StudioCuratorState | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setState(await getStudioCurator(channel.id));
    } catch {
      setState(null);
    }
  }, [channel.id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function act(apply: boolean, id: string) {
    setBusy(true);
    try {
      if (apply) {
        await applyStudioSuggestion(id);
        toast({ text: "Tune-up applied. The programme rebuilds.", tone: "success" });
        await reload();
      } else {
        await dismissStudioSuggestion(id);
      }
      await load();
    } catch (err) {
      toast({ text: err instanceof Error ? err.message : "That didn’t work.", tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  if (!state) return null;
  const week = state.week || { aired: 0, watched: 0 };
  const tuneup = state.tuneup;
  const pending = tuneup?.status === "pending" ? tuneup : null;

  return (
    <section className="lsl-card" aria-labelledby="lsl-tuneup-h" data-testid="lsl-tuneup">
      <div className="lsl-card-h">
        <h3 className="lst-h3" id="lsl-tuneup-h">
          Tune-up
        </h3>
        <span className="lst-mut lsl-checked" data-testid="lsl-week">
          {week.aired
            ? `This week: tuned in to ${week.watched} of ${week.aired} airings`
            : "Nothing aired this week yet"}
        </span>
      </div>
      {pending ? (
        <div className="lsc-pending">
          <ul className="lsc-picks">
            {(pending.lines || []).map((line) => (
              <li key={line} className="lsc-line">
                {line}
              </li>
            ))}
          </ul>
          <div className="lsc-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy}
              data-testid="lsl-tuneup-apply"
              onClick={() => void act(true, pending.id)}
            >
              Apply
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={busy}
              data-testid="lsl-tuneup-dismiss"
              onClick={() => void act(false, pending.id)}
            >
              Not now
            </button>
          </div>
        </div>
      ) : (
        <p className="lst-mut lsl-empty">
          {tuneup?.status === "applied"
            ? "Last week’s tune-up is applied. The next one comes after a week of watching."
            : "Each week the curator reads what the household tuned in to and suggests changes here and in your bell."}
        </p>
      )}
    </section>
  );
}
