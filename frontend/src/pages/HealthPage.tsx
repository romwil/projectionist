import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { downloadAdminBackupSnapshot, getAdminHealthSummary } from "../api/client";
import Button from "../components/Button";
import InlineAlert from "../components/InlineAlert";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import HouseholdPulseCard from "../components/HouseholdPulseCard";
import KitRow from "../components/kit/KitRow";
import StatusPill from "../components/kit/StatusPill";
import OffsiteBackupRow from "./admin/OffsiteBackupRow";
import TmdbDataCard from "../components/admin/TmdbDataCard";
import ServerSpeedCard from "../components/admin/ServerSpeedCard";
import WatchLedgerCard from "../components/admin/WatchLedgerCard";
import SetupChecklist from "./admin/SetupChecklist";
import WeeklyCheckup from "./admin/WeeklyCheckup";
import OwnerHealthHero from "../components/OwnerHealthHero";
import OwnerNowPlayingBreakdown from "../components/OwnerNowPlayingBreakdown";
import {
  antennaHealthLine,
  arrivalsHealthLine,
  formatBackupWhen,
  formatBytes,
  formatProblemTime,
  formatUptime,
  playingSentence,
  problemLevelLabel,
  type HealthSummary,
} from "../lib/healthSummary";
import { HEALTH_TABS, resolveHealthTab } from "../lib/healthTabs.js";
import LlmUsagePage from "./LlmUsagePage";
import SecurityAuditPanel from "./SecurityAuditPanel";

const SUMMARY_REFRESH_MS = 30_000;

function HealthSummaryCards() {
  const [summary, setSummary] = useState<HealthSummary | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = () =>
      getAdminHealthSummary()
        .then((body) => {
          const next = body as unknown as HealthSummary;
          if (!alive) return;
          setSummary(next);
          setFailed(false);
        })
        .catch(() => {
          if (alive) setFailed(true);
        });
    void load();
    const timer = window.setInterval(load, SUMMARY_REFRESH_MS);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  if (!summary) {
    return failed ? (
      <p className="status status-secondary" data-testid="health-summary-error">
        The health summary did not load. The tabs below still work.
      </p>
    ) : null;
  }

  const { server, playing, disk, backup, arrivals, problems } = summary;
  return (
    <>
      <div className="health-cards" data-testid="health-cards">
        <div className="health-card" data-testid="health-card-server">
          <div className="health-card-label">Server</div>
          <div className="health-card-value">{server.version}</div>
          <div className="health-card-sub">
            {server.status === "healthy" ? (
              <StatusPill tone="ok">Healthy</StatusPill>
            ) : (
              <StatusPill tone="warn">Needs a look</StatusPill>
            )}{" "}
            · {formatUptime(server.uptime_s)}
          </div>
        </div>
        <div className="health-card" data-testid="health-card-playing">
          <div className="health-card-label">Playing now</div>
          <div className="health-card-value">{playing.total}</div>
          <div className="health-card-sub">{playingSentence(playing)}</div>
        </div>
        <div className="health-card" data-testid="health-card-disk">
          <div className="health-card-label">Disk</div>
          <div className="health-card-value">{disk ? `${disk.used_percent} %` : "—"}</div>
          <div className="health-card-sub">
            {disk ? `${formatBytes(disk.free_bytes)} free on ${disk.path}` : "No disk to read"}
          </div>
          {disk ? (
            <div className="health-card-meter" aria-hidden="true">
              <i style={{ width: `${Math.min(100, Math.max(0, disk.used_percent))}%` }} />
            </div>
          ) : null}
        </div>
        <div className="health-card" data-testid="health-card-backup">
          <div className="health-card-label">Last backup</div>
          <div className="health-card-value">
            {backup ? formatBackupWhen(backup.latest_at) : "None yet"}
          </div>
          <div className="health-card-sub">
            {backup
              ? `${formatBytes(backup.size_bytes)} · ${backup.kept} kept`
              : "The nightly backup has not run"}
          </div>
        </div>
      </div>

      {arrivals ? (
        <div className="health-arrivals-line" data-testid="health-arrivals-line">
          <span>{arrivalsHealthLine(arrivals, summary.generated_at)}</span>
          {arrivals.stale ? (
            <StatusPill tone="warn" testId="health-arrivals-warn">
              Quiet
            </StatusPill>
          ) : null}
        </div>
      ) : null}

      {summary.preroll?.needs_attention ? (
        <div className="health-arrivals-line" data-testid="health-preroll-line">
          <span>Play pre-rolls are on, but no clip can be read.</span>
          <StatusPill tone="warn" testId="health-preroll-warn">
            No clip
          </StatusPill>
        </div>
      ) : summary.preroll?.play_on ? (
        <div className="health-arrivals-line" data-testid="health-preroll-line">
          <span>
            Play pre-rolls: {summary.preroll.files_readable} readable clip
            {summary.preroll.files_readable === 1 ? "" : "s"}
            {summary.preroll.folder ? ` in ${summary.preroll.folder}` : ""}.
          </span>
        </div>
      ) : null}

      {summary.antenna ? (
        <div className="health-arrivals-line" data-testid="health-antenna-line">
          <span>{antennaHealthLine(summary.antenna)}</span>
          {summary.antenna.online < summary.antenna.tuners ? (
            <StatusPill tone="warn" testId="health-antenna-warn">
              Tuner offline
            </StatusPill>
          ) : null}
        </div>
      ) : null}

      <section className="kit-card kit-card--rows health-problems" data-testid="health-problems">
        <KitRow title="Recent problems" description="The last 24 hours, newest first">
          <Link className="ghost" to="/admin/logs" data-testid="health-open-logs">
            Open logs
          </Link>
        </KitRow>
        {problems.length ? (
          <div className="health-log" data-testid="health-problem-lines">
            {problems.map((line, index) => {
              const label = problemLevelLabel(line.level);
              return (
                <div key={`${line.at}-${index}`} className="health-log-line">
                  {formatProblemTime(line.at)} {label === "ERROR" ? <b>Error</b> : <em>Warning</em>}{" "}
                  {line.message}
                </div>
              );
            })}
          </div>
        ) : (
          <p className="health-log health-log-empty" data-testid="health-problems-empty">
            Nothing went wrong in the last 24 hours.
          </p>
        )}
      </section>
    </>
  );
}

function HealthKeepSafe() {
  const [backupAcknowledged, setBackupAcknowledged] = useState(false);
  const [exportingSnapshot, setExportingSnapshot] = useState(false);
  const [exportingTaste, setExportingTaste] = useState(false);
  const [snapshotAlert, setSnapshotAlert] = useState<{ type: string; message: string } | null>(null);
  const [tasteAlert, setTasteAlert] = useState<{ type: string; message: string } | null>(null);

  async function downloadSnapshot() {
    setExportingSnapshot(true);
    setSnapshotAlert(null);
    try {
      const { blob, filename } = await downloadAdminBackupSnapshot();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      setSnapshotAlert({ type: "success", message: "Household backup downloaded." });
    } catch (error) {
      setSnapshotAlert({
        type: "error",
        message: (error as { message?: string }).message || "Snapshot download failed.",
      });
    } finally {
      setExportingSnapshot(false);
    }
  }

  async function exportTaste() {
    setExportingTaste(true);
    setTasteAlert(null);
    try {
      const response = await fetch("/api/me/taste-export", { credentials: "include" });
      if (!response.ok) throw new Error(`Export failed (${response.status})`);
      const blob = await response.blob();
      const disposition = response.headers.get("Content-Disposition") || "";
      const match = disposition.match(/filename="([^"]+)"/);
      const filename = match?.[1] || "projectionist-my-taste.json";
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
      setTasteAlert({ type: "success", message: "Taste data downloaded." });
    } catch (error) {
      setTasteAlert({
        type: "error",
        message: (error as { message?: string }).message || "Taste data export failed.",
      });
    } finally {
      setExportingTaste(false);
    }
  }

  return (
    <>
      <div className="olp-row" id="admin-backup-snapshot" data-testid="admin-backup-snapshot">
        <div className="olp-row-copy">
          <p className="olp-row-title">Full household backup</p>
          <p className="olp-row-desc">Includes every member&apos;s chats, watch history, settings, and library database.</p>
          <label className="olp-backup-ack" data-testid="admin-backup-snapshot-ack">
            <input
              type="checkbox"
              checked={backupAcknowledged}
              onChange={(event) => setBackupAcknowledged(event.target.checked)}
            />
            <span>I&apos;ll store this like a password vault.</span>
          </label>
          <InlineAlert type={snapshotAlert?.type} message={snapshotAlert?.message} />
        </div>
        <div className="olp-row-actions">
          <Button
            variant="secondary"
            size="sm"
            data-testid="admin-backup-snapshot-button"
            onClick={() => void downloadSnapshot()}
            disabled={exportingSnapshot || !backupAcknowledged}
          >
            {exportingSnapshot ? "Preparing…" : "Back up now"}
          </Button>
        </div>
      </div>
      <div className="olp-row" data-testid="my-taste-export">
        <div className="olp-row-copy">
          <p className="olp-row-title">Export your taste data</p>
          <p className="olp-row-desc">Download your ratings, lists, preferences, and reviews as JSON.</p>
          <InlineAlert type={tasteAlert?.type} message={tasteAlert?.message} />
        </div>
        <div className="olp-row-actions">
          <Button
            variant="secondary"
            size="sm"
            data-testid="my-taste-export-button"
            onClick={() => void exportTaste()}
            disabled={exportingTaste}
          >
            {exportingTaste ? "Preparing…" : "Export"}
          </Button>
        </div>
      </div>
    </>
  );
}

export default function HealthPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = resolveHealthTab(searchParams.get("tab"));

  function selectTab(nextTab: string) {
    const resolved = resolveHealthTab(nextTab);
    if (resolved === "sync") {
      setSearchParams({}, { replace: true });
      return;
    }
    setSearchParams({ tab: resolved }, { replace: true });
  }

  return (
    <div className="admin-page health-page" data-testid="health-page">
      <header className="settings-page-header health-page-header">
        <h1 className="settings-page-title">Health</h1>
        <p className="settings-page-lead">How the server is doing right now.</p>
      </header>
      <AdminStatusStrip testId="system-health-status">
        Server, disk, backups, and this week&apos;s check-up.
      </AdminStatusStrip>

      <HealthSummaryCards />
      <ServerSpeedCard />
      <WatchLedgerCard />
      <HouseholdPulseCard />
      <section className="config-section" id="health-backups" data-testid="health-backups">
        <h2>Backups</h2>
        <HealthKeepSafe />
        <OffsiteBackupRow />
      </section>
      <TmdbDataCard />
      <SetupChecklist />
      <WeeklyCheckup />
      <OwnerHealthHero />
      <OwnerNowPlayingBreakdown />
      <p className="wizard-note" data-testid="health-digest-link">
        This week in your library lives on{" "}
        <Link to="/admin/letters/letters">Letters &amp; alerts → Letters</Link>.
      </p>

      <div
        className="explore-media-tabs health-tabs"
        role="tablist"
        aria-label="Health sections"
        data-testid="health-tabs"
      >
        {HEALTH_TABS.map((entry) => (
          <button
            key={entry.id}
            type="button"
            role="tab"
            aria-selected={tab === entry.id}
            className={`explore-media-tab${tab === entry.id ? " is-active" : ""}`}
            data-testid={entry.testId}
            onClick={() => selectTab(entry.id)}
          >
            {entry.label}
          </button>
        ))}
      </div>

      <div className="health-tab-panel" data-testid={`health-panel-${tab}`}>
        {tab === "sync" ? (
          <p className="wizard-note" data-testid="health-library-moved">
            Library charts live on{" "}
            <Link to="/admin/library/knowledge">Library → Collections & knowledge</Link>. Purge
            candidates live on <Link to="/admin/library/cleanup">Library → Clean-up</Link>.
          </p>
        ) : null}
        {tab === "usage" ? <LlmUsagePage embedded /> : null}
        {tab === "issues" ? (
          <p className="wizard-note" data-testid="health-issues-moved">
            Media reports live on <Link to="/admin/library/fix-ups">Library → Fix-ups</Link>.
          </p>
        ) : null}
        {tab === "security" ? <SecurityAuditPanel /> : null}
      </div>
    </div>
  );
}
