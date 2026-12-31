import { useEffect, useState } from "react";
import { getRematchRepairs } from "../../api/client";
import { mapRepairApiItem } from "../../lib/ownerTools";
import RepairMiss from "../../pages/admin/RepairMiss";
import { EmptyState, PartError, Skeleton } from "../states";

type StillUnmatchedListProps = {
  onRematch?: (item: Record<string, unknown>) => void;
  onRetry?: (item: Record<string, unknown>) => void | Promise<void>;
  onSkip?: (item: Record<string, unknown>) => void | Promise<void>;
  onInvestigate?: (item: Record<string, unknown>) => void;
  onUseRadarr?: (item: Record<string, unknown>) => void | Promise<void>;
  onUsePlex?: (item: Record<string, unknown>) => void | Promise<void>;
  retryingId?: string | number;
  skippingId?: string | number;
  actingId?: string | number;
};

export default function StillUnmatchedList({
  onRematch,
  onRetry,
  onSkip,
  onInvestigate,
  onUseRadarr,
  onUsePlex,
  retryingId,
  skippingId,
  actingId,
}: StillUnmatchedListProps) {
  const [items, setItems] = useState<Record<string, unknown>[] | null>(null);
  const [failed, setFailed] = useState("");

  async function load() {
    setFailed("");
    try {
      const body = await getRematchRepairs();
      const rows = Array.isArray(body?.items) ? body.items : [];
      setItems(rows.map((row: Record<string, unknown>) => mapRepairApiItem(row)));
    } catch (error) {
      setItems(null);
      setFailed((error as { message?: string }).message || "The unmatched list did not load.");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  return (
    <div
      className="libraries-hub-panel is-active-panel"
      id="libraries-panel-unmatched"
      data-testid="libraries-panel-unmatched"
    >
      <section className="owner-tool-card">
        <h2>Still unmatched</h2>
        <p className="owner-tool-lead">
          Radarr and Sonarr misses the rematch list still holds. The same repair actions as Repair.
        </p>
        {items == null && !failed ? (
          <Skeleton kind="row" count={3} testId="still-unmatched-wait" />
        ) : null}
        {failed ? (
          <PartError
            cause={failed}
            onRetry={() => void load()}
            isOwner
            testId="still-unmatched-fail"
          />
        ) : null}
        {items && !items.length ? (
          <EmptyState
            isOwner
            allClear
            title="Nothing still unmatched"
            body="Failed Radarr registers and Sonarr searches would list here."
            testId="still-unmatched-none"
          />
        ) : null}
        {items && items.length ? (
          <RepairMiss
            items={items}
            heading="Repair these misses"
            onRematch={onRematch}
            onRetry={onRetry}
            onSkip={onSkip}
            onInvestigate={onInvestigate}
            onUseRadarr={onUseRadarr}
            onUsePlex={onUsePlex}
            retryingId={retryingId}
            skippingId={skippingId}
            actingId={actingId}
          />
        ) : null}
      </section>
    </div>
  );
}
