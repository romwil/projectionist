import { useEffect, useState } from "react";
import { cancelWeeklyRail, generateWeeklyRail, getWeeklyRailStatus } from "../../api/client";
import { InlineBusy } from "../states";
import ActionError from "../states/ActionError";

export default function WeeklyRailTaskPanel() {
  const [job, setJob] = useState<Record<string, unknown> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function poll() {
      try {
        const snap = await getWeeklyRailStatus();
        if (!cancelled) {
          setJob(snap as Record<string, unknown>);
          setBusy(Boolean(snap?.busy));
        }
      } catch {
        /* keep last snapshot */
      }
    }
    void poll();
    const interval = window.setInterval(() => void poll(), 2000);
    return () => {
      cancelled = true;
      window.clearInterval(interval);
    };
  }, []);

  async function start() {
    setBusy(true);
    setError("");
    try {
      setJob((await generateWeeklyRail()) as Record<string, unknown>);
    } catch (err) {
      setError((err as { message?: string }).message || "Could not rebuild the weekly rails.");
      setBusy(false);
    }
  }

  async function cancel() {
    setError("");
    try {
      setJob((await cancelWeeklyRail()) as Record<string, unknown>);
      setBusy(false);
    } catch (err) {
      setError((err as { message?: string }).message || "Could not cancel.");
    }
  }

  const running = busy || Boolean(job?.busy);
  const progress = String(job?.message || job?.phase || "");

  return (
    <div className="scheduled-task-cadence" data-testid="tasks-weekly-rail">
      <h4 className="scheduled-task-cadence-title">Members’ For-you rails</h4>
      <p className="scheduled-task-meta">
        Rebuild each member’s weekly For-you rail now. The scheduled job still runs on its own.
      </p>
      <div className="owner-rail-actions">
        <button
          type="button"
          className="primary"
          data-testid="tasks-weekly-rail-generate"
          disabled={running}
          onClick={() => void start()}
        >
          Rebuild members’ For-you rails now
        </button>
        {running ? (
          <button
            type="button"
            className="ghost"
            data-testid="tasks-weekly-rail-cancel"
            onClick={() => void cancel()}
          >
            Stop
          </button>
        ) : null}
        {running ? (
          <InlineBusy
            label={progress || "Rebuilding rails…"}
            usually="usually a few minutes"
            testId="tasks-weekly-rail-busy"
          />
        ) : null}
      </div>
      {error ? <ActionError message={error} testId="tasks-weekly-rail-fail" /> : null}
    </div>
  );
}
