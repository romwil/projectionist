import { useEffect, useRef, useState } from "react";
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

/** `refreshKey` changes when outbound email or Apprise is saved, so the channel line reloads. */
export default function OwnerAlertRows({ refreshKey = 0 }: { refreshKey?: number }) {
  const [data, setData] = useState<OwnerAlerts | null>(null);
  const [error, setError] = useState("");
  const saveSeq = useRef(0);

  useEffect(() => {
    let cancelled = false;
    getOwnerAlerts()
      .then((next) => {
        if (!cancelled) setData(next);
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  const toggle = async (kind: OwnerAlertKind, enabled: boolean) => {
    const seq = ++saveSeq.current;
    setError("");
    setData((prev) =>
      prev
        ? { ...prev, kinds: prev.kinds.map((k) => (k.id === kind ? { ...k, enabled } : k)) }
        : prev,
    );
    try {
      const next = await saveOwnerAlerts({ [kind]: enabled });
      if (seq === saveSeq.current) setData(next);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
      const next = await getOwnerAlerts().catch(() => null);
      if (next && seq === saveSeq.current) setData(next);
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
