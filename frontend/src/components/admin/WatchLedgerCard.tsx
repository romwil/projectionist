import { useEffect, useState } from "react";
import { getWatchTrackerStatus, repairWatchIdentities } from "../../api/client";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import { watchLedgerLines, watchLedgerNeedsRepair } from "../../lib/ownerTools";
import { EmptyState, InlineBusy, PartError, Skeleton } from "../states";
import ActionError from "../states/ActionError";

export default function WatchLedgerCard() {
  const { confirm, modal } = useConfirmModal();
  const [status, setStatus] = useState<Record<string, unknown> | null>(null);
  const [failed, setFailed] = useState("");
  const [repairing, setRepairing] = useState(false);
  const [repairNote, setRepairNote] = useState("");
  const [repairError, setRepairError] = useState("");

  async function load() {
    setFailed("");
    try {
      const body = await getWatchTrackerStatus();
      setStatus(body as Record<string, unknown>);
    } catch (error) {
      setStatus(null);
      setFailed((error as { message?: string }).message || "The watch ledger did not load.");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function repair() {
    const ok = await confirm({
      title: "Repair account links",
      body: "Refresh Plex account links and attach watch events that have no household member yet? Titles are not shown.",
      confirmLabel: "Repair account links",
    });
    if (!ok) return;
    setRepairing(true);
    setRepairError("");
    setRepairNote("");
    try {
      const result = await repairWatchIdentities();
      if (result?.status === "skipped") {
        setRepairNote("Plex is not connected, so the links were left as they are.");
      } else {
        setRepairNote("Account links were refreshed.");
      }
      await load();
    } catch (error) {
      setRepairError((error as { message?: string }).message || "The repair did not finish.");
    } finally {
      setRepairing(false);
    }
  }

  return (
    <section className="owner-tool-card" data-testid="health-watch-ledger">
      <h2>Watch ledger</h2>
      <p className="owner-tool-lead">How watch history is keeping up. Titles stay off this card.</p>
      {!status && !failed ? (
        <Skeleton kind="line" count={3} testId="health-watch-ledger-wait" />
      ) : null}
      {failed ? (
        <PartError
          cause={failed}
          onRetry={() => void load()}
          isOwner
          testId="health-watch-ledger-fail"
        />
      ) : null}
      {status && Number(status.events_total || 0) === 0 ? (
        <EmptyState
          isOwner
          allClear
          title="No watch events yet"
          body="The ledger fills as Plex history and plays arrive. Nothing to repair."
          testId="health-watch-ledger-none"
        />
      ) : null}
      {status && Number(status.events_total || 0) > 0 ? (
        <ul className="owner-ledger-lines" data-testid="health-watch-ledger-lines">
          {watchLedgerLines(status).map((line) => (
            <li key={line} className="owner-ledger-line">
              {line}
            </li>
          ))}
        </ul>
      ) : null}
      <div className="owner-rail-actions">
        <button
          type="button"
          className="ghost"
          data-testid="health-watch-ledger-repair"
          disabled={repairing}
          onClick={() => void repair()}
        >
          Repair account links
        </button>
        {repairing ? (
          <InlineBusy label="Repairing account links…" testId="health-watch-ledger-busy" />
        ) : null}
      </div>
      {status && watchLedgerNeedsRepair(status) ? (
        <p className="owner-tool-lead">Some events are not linked to a household account yet.</p>
      ) : null}
      {repairNote ? (
        <p className="owner-tool-lead" data-testid="health-watch-ledger-note">
          {repairNote}
        </p>
      ) : null}
      {repairError ? (
        <ActionError message={repairError} testId="health-watch-ledger-repair-fail" />
      ) : null}
      {modal}
    </section>
  );
}
