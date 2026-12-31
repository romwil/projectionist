import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import {
  completeMondayPass,
  getOwnerOpsOverview,
  runMondayCatchUp,
  setOwnerChecklistMark,
} from "../../api/client";
import Button from "../../components/Button";
import { taskDisplayName } from "../../lib/scheduledTasks.js";
import "../../components/OwnerOpsOverview.css";

function formatWhen(epochSeconds: unknown) {
  const n = Number(epochSeconds);
  if (!Number.isFinite(n) || n <= 0) return "";
  return new Date(n * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

const STEP_STATUS_COPY: Record<string, string> = {
  done: "Done",
  reviewed: "Reviewed",
  pending: "To do",
};

/** System → Health: the weekly check-up (was Monday pass). */
export default function WeeklyCheckup() {
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const { hash } = useLocation();

  const load = useCallback(async () => {
    try {
      setData(await getOwnerOpsOverview());
      setError("");
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn't load the weekly check-up.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    const id = hash.replace(/^#/, "");
    if (!data || !id) return;
    document.getElementById(id)?.scrollIntoView({ block: "start" });
  }, [hash, data]);

  async function act(key: string, fn: () => Promise<unknown>, message = "") {
    if (busy) return;
    setBusy(key);
    setNotice("");
    try {
      await fn();
      if (message) setNotice(message);
      await load();
    } catch (err) {
      setNotice((err as { message?: string })?.message || "That didn't work. Try again.");
    } finally {
      setBusy("");
    }
  }

  const monday = data?.monday;
  const activity = data?.activity_7d;
  if (error) {
    return (
      <p className="wizard-note" role="status" data-testid="weekly-checkup-error">
        {error}
      </p>
    );
  }
  if (!monday) return null;

  return (
    <section className="config-section owner-ops-monday" id="monday-pass" data-testid="monday-pass-checklist">
      <div className="owner-ops-head">
        <div>
          <h2>Weekly check-up</h2>
          <p className="wizard-note">
            About 20 minutes, in this order. Steps tick themselves when the number is healthy;
            otherwise mark them reviewed.
          </p>
        </div>
        <p className="owner-ops-stamp" data-testid="monday-pass-stamp">
          {monday.completed_at
            ? `Done this week · ${formatWhen(monday.completed_at)}`
            : monday.last_completed_at
              ? `Last done ${formatWhen(monday.last_completed_at)}`
              : "Not done yet"}
        </p>
      </div>
      <ol className="owner-ops-list owner-ops-steps">
        {(monday.steps || []).map((step: any) => {
          const done = step.status !== "pending";
          return (
            <li key={step.id} className={`owner-ops-row status-${step.status}`} data-testid={`monday-step-${step.id}`}>
              <span className="material-symbols-outlined owner-ops-check" aria-hidden="true">
                {done ? "check_circle" : "radio_button_unchecked"}
              </span>
              <div className="owner-ops-row-text">
                <span className="owner-ops-row-title">
                  <Link to={step.to}>{step.label}</Link>
                  {step.metric ? <span className="owner-ops-metric">{step.metric}</span> : null}
                </span>
                <span className="owner-ops-row-detail">{step.detail}</span>
              </div>
              <span className="owner-ops-chip" data-testid={`monday-step-status-${step.id}`}>
                {STEP_STATUS_COPY[step.status] || step.status}
              </span>
              <div className="owner-ops-row-actions">
                {step.id === "catchup" && step.status === "pending" ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    data-testid="monday-catchup-run"
                    disabled={Boolean(busy)}
                    onClick={() =>
                      act("catchup", async () => {
                        const result: any = await runMondayCatchUp();
                        const names = (result?.queued || []).map(taskDisplayName).join(", ");
                        setNotice(names ? `Queued: ${names}` : "");
                      })
                    }
                  >
                    {busy === "catchup" ? "Queueing…" : "Run catch-up"}
                  </Button>
                ) : null}
                {step.status === "pending" ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    data-testid={`monday-step-review-${step.id}`}
                    disabled={Boolean(busy)}
                    onClick={() => act(step.id, () => setOwnerChecklistMark("monday", step.id, "reviewed"))}
                  >
                    Mark reviewed
                  </Button>
                ) : step.status === "reviewed" || (step.status === "done" && step.marked_at) ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    data-testid={`monday-step-undo-${step.id}`}
                    disabled={Boolean(busy)}
                    onClick={() => act(step.id, () => setOwnerChecklistMark("monday", step.id, "pending"))}
                  >
                    Undo
                  </Button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ol>
      <div className="config-actions">
        <Button
          variant="primary"
          data-testid="monday-pass-complete"
          disabled={Boolean(busy) || !monday.ready || Boolean(monday.completed_at)}
          onClick={() => act("complete", () => completeMondayPass(), "Weekly check-up done. See you next week.")}
        >
          {monday.completed_at ? "Check-up done" : "Mark check-up done"}
        </Button>
      </div>
      {notice ? (
        <p className="wizard-note" role="status" data-testid="owner-ops-notice">
          {notice}
        </p>
      ) : null}
      {activity ? (
        <p className="wizard-note owner-ops-activity" data-testid="owner-ops-activity">
          On this server, last 7 days: {Number(activity.chat_turns) || 0} chat turns ·{" "}
          {Number(activity.plays) || 0} plays in Projectionist · {Number(activity.plays_from_picks) || 0} from a
          pick (confirmed).{" "}
          <span data-testid="owner-ops-activity-likely">
            Likely: {Number(activity.plays_likely_from_picks) || 0} played in Plex within 7 days of being suggested
            to that same person — not counted as confirmed.
          </span>{" "}
          Counted here; nothing leaves your server.
        </p>
      ) : null}
    </section>
  );
}
