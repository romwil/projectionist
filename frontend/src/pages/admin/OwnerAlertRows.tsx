import { useEffect, useRef, useState, type MutableRefObject } from "react";
import {
  getOwnerAlerts,
  saveOwnerAlerts,
  type OwnerAlertKind,
  type OwnerAlerts,
} from "../../api/client";
import InlineAlert from "../../components/InlineAlert";
import SettingsToggle from "../../components/settings/SettingsToggle";

const KIND_DESC: Record<OwnerAlertKind, string> = {
  backup: "No off-box copy for 36 hours.",
  secrets: "Saved service keys can't be read.",
  people: "Someone has waited days to join.",
  recovery: "The owner password from the container didn't apply.",
};

function lastSent(at?: number | null): string {
  if (!at) return "Not sent yet.";
  return `Last sent ${new Date(at * 1000).toLocaleString()}.`;
}

function enqueue<T>(queue: MutableRefObject<Promise<unknown>>, work: () => Promise<T>): Promise<T> {
  const run = queue.current.then(work, work);
  queue.current = run.catch(() => undefined);
  return run;
}

function keepIn(ref: MutableRefObject<OwnerAlerts | null>) {
  return (next: OwnerAlerts): OwnerAlerts => {
    ref.current = next;
    return next;
  };
}

/** `refreshKey` changes when outbound email or Apprise is saved, so the channel line reloads. */
export default function OwnerAlertRows({ refreshKey = 0 }: { refreshKey?: number }) {
  const [data, setData] = useState<OwnerAlerts | null>(null);
  const [error, setError] = useState("");
  // Loads and saves run one at a time, and only the newest one's outcome (rows and
  // error) is shown, so an older answer can't undo a later change or its message.
  const seq = useRef(0);
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  // The last rows the server answered with; what the switches go back to when nothing loads.
  const confirmed = useRef<OwnerAlerts | null>(null);

  useEffect(() => {
    let cancelled = false;
    const mine = ++seq.current;
    const current = () => !cancelled && mine === seq.current;
    enqueue(queue, () => getOwnerAlerts().then(keepIn(confirmed)))
      .then((next) => {
        if (!current()) return;
        setData(next);
        setError("");
      })
      .catch((err: unknown) => {
        if (current()) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  const toggle = async (kind: OwnerAlertKind, enabled: boolean) => {
    const mine = ++seq.current;
    setError("");
    setData((prev) =>
      prev
        ? { ...prev, kinds: prev.kinds.map((k) => (k.id === kind ? { ...k, enabled } : k)) }
        : prev,
    );
    try {
      const next = await enqueue(queue, () =>
        saveOwnerAlerts({ [kind]: enabled }).then(keepIn(confirmed)),
      );
      if (mine === seq.current) setData(next);
    } catch (err: unknown) {
      await enqueue(queue, () => getOwnerAlerts().then(keepIn(confirmed))).catch(() => null);
      if (mine !== seq.current) return;
      setData(confirmed.current);
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const ready = !!data && (data.email_ready || data.apprise_ready);

  return (
    <div data-testid="owner-alerts">
      <div className="mna-row">
        <div className="mna-row-copy">
          <p className="mna-row-title">Needs attention</p>
          <p className="mna-row-desc">
            Red rows on Admin → Overview go out by email and push, each at most once a day. Only
            while Projectionist runs: noticing a server that is down is up to your own monitor.
          </p>
        </div>
      </div>
      {data && !ready ? (
        <div className="mna-pad">
          <p className="mna-row-desc" data-testid="owner-alerts-no-channel">
            Set up outbound email or Apprise first; until then these stay on Admin → Overview.
          </p>
        </div>
      ) : null}
      {(data?.kinds || []).map((kind) => (
        <div className="mna-row" key={kind.id} data-testid={`owner-alert-${kind.id}`}>
          <div className="mna-row-copy">
            <p className="mna-row-title">{kind.label}</p>
            <p className="mna-row-desc">
              {KIND_DESC[kind.id]} {lastSent(kind.last_sent_at)}
            </p>
          </div>
          <div className="mna-row-actions">
            <SettingsToggle
              id={`owner-alert-${kind.id}-toggle`}
              checked={kind.enabled}
              onChange={(v) => void toggle(kind.id, v)}
              label={`Send ${kind.label} alerts`}
              hideLabel
              testId={`owner-alert-${kind.id}-toggle`}
            />
          </div>
        </div>
      ))}
      {error ? (
        <div className="mna-pad">
          <InlineAlert type="error" message={error} testId="owner-alerts-error" />
        </div>
      ) : null}
    </div>
  );
}
