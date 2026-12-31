import { useEffect, useState } from "react";
import {
  cancelWeeklyRail,
  generateWeeklyRail,
  getWeeklyRailStatus,
} from "../../api/client";
import AdminExecutionCard from "../AdminExecutionCard";
import InlineAlert from "../InlineAlert";

/** Owner on-demand rebuild of each member’s For you rail. */
export default function WeeklyRailPanel() {
  const [job, setJob] = useState<any | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ type: string; message: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function poll() {
      try {
        const snap = await getWeeklyRailStatus();
        if (!cancelled) {
          setJob(snap);
          setBusy(Boolean(snap?.busy));
        }
      } catch {
        /* keep last snapshot */
      }
    }
    poll();
    const interval = setInterval(poll, 2000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  async function handleGenerate() {
    setBusy(true);
    setStatus(null);
    try {
      const snap = await generateWeeklyRail();
      setJob(snap);
    } catch (error: unknown) {
      setStatus({
        type: "error",
        message: (error as { message?: string }).message || "Could not rebuild the weekly rails.",
      });
      setBusy(false);
    }
  }

  return (
    <section className="mna-card" data-testid="letters-weekly-rail">
      <h2 className="mna-ch">For you rails</h2>
      <p className="mna-row-desc">
        Rebuild each member’s weekly For you rail now. The scheduled job still runs on its own.
      </p>
      <div className="settings-actions">
        <button
          type="button"
          className="ghost"
          onClick={() => void handleGenerate()}
          disabled={busy || Boolean(job?.busy)}
          data-testid="weekly-rail-generate"
        >
          {job?.busy ? "Rebuilding…" : "Rebuild weekly rails"}
        </button>
      </div>
      <AdminExecutionCard
        job={job}
        testId="weekly-rail-progress"
        phaseLabels={{ generating: "Rebuilding rails", done: "Rails ready" }}
        onCancel={async () => {
          try {
            setJob(await cancelWeeklyRail());
          } catch (error: unknown) {
            setStatus({
              type: "error",
              message: (error as { message?: string }).message || "Could not cancel.",
            });
          }
        }}
      />
      <InlineAlert
        type={status?.type || null}
        message={status?.message || null}
        testId="weekly-rail-status"
        onDismiss={() => setStatus(null)}
      />
    </section>
  );
}
