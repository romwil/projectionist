import { useEffect, useId, useState } from "react";
import {
  checkOffsiteBackup,
  copyOffsiteBackupNow,
  getOffsiteBackup,
  saveOffsiteBackup,
  type OffsiteBackup,
  type OffsiteCheck,
} from "../../api/client";
import Button from "../../components/Button";
import InlineAlert from "../../components/InlineAlert";
import StatusPill from "../../components/kit/StatusPill";
import { formatBackupWhen, formatBytes } from "../../lib/healthSummary";

/** A copy older than this shows red here and in Needs attention (server: OFFSITE_STALE_HOURS). */
const STALE_HOURS = 36;

type Alert = { type: "success" | "error"; message: string } | null;

function lastCopyLine(data: OffsiteBackup | null, nowS: number): string {
  const state = data?.state || {};
  if (!data?.enabled) return "Off. The daily backup stays on the same disk as Projectionist.";
  if (!state.last_ok_at) {
    return state.last_error ? `No copy yet. ${state.last_error}` : "No copy yet.";
  }
  const parts = [`Last copy ${formatBackupWhen(state.last_ok_at)}`];
  if (state.last_ok_size) parts.push(formatBytes(state.last_ok_size));
  parts.push(`${data.keep} kept`);
  let line = parts.join(" · ");
  if (state.last_error && (state.last_error_at || 0) > state.last_ok_at)
    line += `. Then: ${state.last_error}`;
  if (nowS - state.last_ok_at >= STALE_HOURS * 3600) line += " Older than a day and a half.";
  return line;
}

function checkLine(check: OffsiteCheck): string {
  if (!check.ok) return check.problems.join(" ");
  const free =
    check.free_bytes != null ? `${formatBytes(check.free_bytes)} free` : "free space unknown";
  const need = check.need_bytes ? `, a copy is about ${formatBytes(check.need_bytes)}` : "";
  return `Ready: writable, ${free}${need}.`;
}

export default function OffsiteBackupRow() {
  const [data, setData] = useState<OffsiteBackup | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [dir, setDir] = useState("/backups");
  const [keep, setKeep] = useState(14);
  const [busy, setBusy] = useState<"" | "check" | "save" | "copy">("");
  const [alert, setAlert] = useState<Alert>(null);
  const [nowS, setNowS] = useState(0);
  const fieldId = useId();

  const apply = (next: OffsiteBackup) => {
    setNowS(Date.now() / 1000);
    setData(next);
    setEnabled(next.enabled);
    setDir(next.dir || "/backups");
    setKeep(next.keep || 14);
  };

  useEffect(() => {
    let cancelled = false;
    getOffsiteBackup()
      .then((next) => {
        if (!cancelled) apply(next);
      })
      .catch(() => {
        if (!cancelled) setData(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const run = async (kind: "check" | "save" | "copy", work: () => Promise<Alert>) => {
    setBusy(kind);
    setAlert(null);
    try {
      setAlert(await work());
    } catch (error) {
      setAlert({ type: "error", message: error instanceof Error ? error.message : String(error) });
    } finally {
      setBusy("");
    }
  };

  const lastOk = data?.state?.last_ok_at || 0;
  const tone = !data?.enabled ? "mut" : lastOk && nowS - lastOk < STALE_HOURS * 3600 ? "ok" : "err";
  const label = !data?.enabled ? "Off" : tone === "ok" ? "Copied" : "Needs a look";
  const dirty = !!data && (enabled !== data.enabled || dir !== data.dir || keep !== data.keep);

  return (
    <div id="admin-backup-offsite" data-testid="admin-backup-offsite">
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-title">Off-box copy</p>
          <p className="olp-row-desc" data-testid="admin-backup-offsite-last">
            {lastCopyLine(data, nowS)}
          </p>
        </div>
        <StatusPill tone={tone} testId="admin-backup-offsite-status">
          {label}
        </StatusPill>
      </div>
      <div className="olp-row-body olp-offsite-form">
        <label className="olp-backup-ack" htmlFor={`${fieldId}-on`}>
          <input
            id={`${fieldId}-on`}
            aria-label="Copy the daily backup off the box"
            type="checkbox"
            checked={enabled}
            onChange={(event) => setEnabled(event.target.checked)}
            data-testid="admin-backup-offsite-enabled"
          />
          <span>Copy the daily backup to another disk or share</span>
        </label>
        <label className="olp-offsite-field" htmlFor={`${fieldId}-dir`}>
          <span>Folder inside the container</span>
          <input
            id={`${fieldId}-dir`}
            aria-label="Folder inside the container"
            type="text"
            value={dir}
            onChange={(event) => setDir(event.target.value)}
            placeholder="/backups"
            data-testid="admin-backup-offsite-dir"
          />
        </label>
        <label className="olp-offsite-field olp-offsite-keep" htmlFor={`${fieldId}-keep`}>
          <span>Copies to keep</span>
          <input
            id={`${fieldId}-keep`}
            aria-label="Copies to keep"
            type="number"
            min={1}
            max={365}
            value={keep}
            onChange={(event) =>
              setKeep(Math.max(1, Math.min(365, Number(event.target.value) || 1)))
            }
            data-testid="admin-backup-offsite-keep"
          />
        </label>
        <p className="olp-row-desc">
          Mount a folder on other storage at that path first (Help → Off-box backups). Restore takes
          these copies like the daily ones.
        </p>
        <div className="olp-row-actions">
          <Button
            variant="secondary"
            size="sm"
            data-testid="admin-backup-offsite-check"
            disabled={!!busy || !dir.trim()}
            onClick={() =>
              run("check", async () => {
                const check = await checkOffsiteBackup(dir.trim());
                return { type: check.ok ? "success" : "error", message: checkLine(check) };
              })
            }
          >
            {busy === "check" ? "Checking…" : "Check destination"}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            data-testid="admin-backup-offsite-save"
            disabled={!!busy || !dirty}
            onClick={() =>
              run("save", async () => {
                apply(await saveOffsiteBackup({ enabled, dir: dir.trim(), keep }));
                return { type: "success", message: "Saved." };
              })
            }
          >
            {busy === "save" ? "Saving…" : "Save"}
          </Button>
          <Button
            variant="secondary"
            size="sm"
            data-testid="admin-backup-offsite-copy"
            disabled={!!busy || !data?.enabled || dirty}
            onClick={() =>
              run("copy", async () => {
                apply(await copyOffsiteBackupNow());
                return { type: "success", message: "Copied and checked." };
              })
            }
          >
            {busy === "copy" ? "Copying…" : "Copy now"}
          </Button>
        </div>
        <InlineAlert
          type={alert?.type}
          message={alert?.message}
          testId="admin-backup-offsite-alert"
        />
      </div>
    </div>
  );
}
