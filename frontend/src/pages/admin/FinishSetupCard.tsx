import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getOwnerOpsOverview, hideFinishSetup, markFinishSetupRemoteRead } from "../../api/client";
import Button from "../../components/Button";
import {
  finishSetupProgress,
  finishSetupVisible,
  orderedFinishSetupItems,
  type FinishSetupState,
} from "../../lib/finishSetup";

export default function FinishSetupCard() {
  const [state, setState] = useState<FinishSetupState | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const data = (await getOwnerOpsOverview()) as { finish_setup?: FinishSetupState };
    setState(data.finish_setup || null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    getOwnerOpsOverview()
      .then((data) => {
        if (!cancelled)
          setState((data as { finish_setup?: FinishSetupState }).finish_setup || null);
      })
      .catch(() => {
        if (!cancelled) setState(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function hide() {
    if (!state || busy) return;
    setBusy(true);
    try {
      await hideFinishSetup(state.fingerprint);
      await load();
    } catch {
      setState((prev) => (prev ? { ...prev, hidden: true } : prev));
    } finally {
      setBusy(false);
    }
  }

  if (!finishSetupVisible(state) || !state) return null;
  const items = orderedFinishSetupItems(state.items);

  return (
    <section
      className="finish-setup-card"
      data-testid="finish-setup-card"
      aria-labelledby="finish-setup-title"
    >
      <div className="finish-setup-head">
        <h2 id="finish-setup-title">Finish setting up</h2>
        <p className="finish-setup-progress" data-testid="finish-setup-progress">
          {finishSetupProgress(state)}
        </p>
      </div>
      <ul className="finish-setup-list">
        {items.map((item) => (
          <li key={item.id} className="finish-setup-row" data-testid={`finish-setup-${item.id}`}>
            <div className="finish-setup-label">
              <b>
                {item.label}
                {item.status === "done" ? <span className="finish-setup-tick"> · Done</span> : null}
              </b>
              <span className="finish-setup-detail">{item.detail}</span>
            </div>
            {item.status === "done" ? null : (
              <Link
                className="btn btn-secondary btn-sm"
                to={item.to}
                data-testid={`finish-setup-open-${item.id}`}
                onClick={() => {
                  if (item.id === "remote") void markFinishSetupRemoteRead();
                }}
              >
                {item.button}
              </Link>
            )}
          </li>
        ))}
      </ul>
      <div className="finish-setup-actions">
        <Button
          variant="secondary"
          size="sm"
          data-testid="finish-setup-hide"
          disabled={busy}
          onClick={() => void hide()}
        >
          Hide for now
        </Button>
      </div>
    </section>
  );
}
