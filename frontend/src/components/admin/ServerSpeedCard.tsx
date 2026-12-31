import { useEffect, useState } from "react";
import { getAdminRuntime } from "../../api/client";
import { runtimeAreaRows } from "../../lib/ownerTools";
import StatusPill from "../kit/StatusPill";
import { PartError, Skeleton } from "../states";

function toneLabel(tone: string) {
  if (tone === "ok") return "Fine";
  if (tone === "warn") return "Slow";
  if (tone === "err") return "Needs a look";
  return "No samples";
}

export default function ServerSpeedCard() {
  const [snapshot, setSnapshot] = useState<Record<string, unknown> | null>(null);
  const [failed, setFailed] = useState("");

  async function load() {
    setFailed("");
    try {
      const body = await getAdminRuntime();
      setSnapshot(body as Record<string, unknown>);
    } catch (error) {
      setSnapshot(null);
      setFailed((error as { message?: string }).message || "Server speed did not load.");
    }
  }

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 30_000);
    return () => window.clearInterval(timer);
  }, []);

  const rows = snapshot ? runtimeAreaRows(snapshot) : [];

  return (
    <section className="owner-tool-card" data-testid="health-server-speed">
      <h2>Server speed</h2>
      <p className="owner-tool-lead">
        Typical and slowest response in each area, against fixed limits.
      </p>
      {!snapshot && !failed ? (
        <Skeleton kind="row" count={4} testId="health-server-speed-wait" />
      ) : null}
      {failed ? (
        <PartError
          cause={failed}
          onRetry={() => void load()}
          isOwner
          testId="health-server-speed-fail"
        />
      ) : null}
      {rows.length ? (
        <ul className="owner-speed-list" data-testid="health-server-speed-lines">
          {rows.map((row) => (
            <li
              key={row.id}
              className="owner-speed-row"
              data-testid={`health-server-speed-${row.id}`}
            >
              <span className="owner-speed-label">{row.label}</span>
              <span className="owner-speed-figures">
                {row.empty ? "No samples yet" : `Typical ${row.typical} · slowest ${row.slowest}`}
              </span>
              <StatusPill tone={row.tone} testId={`health-server-speed-tone-${row.id}`}>
                {toneLabel(row.tone)}
              </StatusPill>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  );
}
