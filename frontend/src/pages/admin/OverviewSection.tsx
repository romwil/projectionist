import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  denyAllAccessRequests,
  dismissAdminAttention,
  getAdminHealthSummary,
  getLiveChannelsStatus,
  getOwnerOpsOverview,
} from "../../api/client";
import Button from "../../components/Button";
import StatusPill from "../../components/kit/StatusPill";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import {
  antennaHealthLine,
  arrivalsHealthLine,
  formatBackupWhen,
  formatUptime,
  playingSentence,
  type HealthSummary,
} from "../../lib/healthSummary";
import FinishSetupCard from "./FinishSetupCard";
import "../../components/OwnerOpsOverview.css";

/**
 * Admin Home: four stats, Needs you grouped by cause, one health strip.
 */
type OverviewSectionProps = {
  libraryStats?: { movies?: number; shows?: number } | null;
  settings?: { features?: { live_channels_enabled?: boolean } } | null;
  appVersion?: string;
};

type NeedsYouRow = {
  id: string;
  kind: string;
  severity: string;
  count: number;
  title: string;
  detail: string;
  to: string;
  bulk?: string[];
};

type WatchHours = {
  hours_7d?: number;
  hours_14d?: number;
  daily_hours?: number[];
  most_watched?: { title?: string; hours?: number } | null;
};

function hoursLabel(value: number | undefined) {
  const hours = Number(value) || 0;
  if (hours <= 0) return "0";
  return hours >= 10 ? String(Math.round(hours)) : hours.toFixed(1);
}

export default function OverviewSection({
  libraryStats,
  settings,
  appVersion,
}: OverviewSectionProps) {
  const liveOn = Boolean(settings?.features?.live_channels_enabled);
  const [healthSummary, setHealthSummary] = useState<HealthSummary | null>(null);
  const [liveChannelsStatus, setLiveChannelsStatus] = useState<any | null>(null);
  const [needsYou, setNeedsYou] = useState<NeedsYouRow[] | null>(null);
  const [watch, setWatch] = useState<WatchHours | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const { confirm, modal } = useConfirmModal();

  const loadOps = useCallback(async () => {
    const data = (await getOwnerOpsOverview()) as { needs_you?: NeedsYouRow[]; watch?: WatchHours };
    setNeedsYou(Array.isArray(data.needs_you) ? data.needs_you : []);
    setWatch(data.watch || null);
    setError("");
  }, []);

  useEffect(() => {
    let cancelled = false;
    getAdminHealthSummary()
      .then((summary) => {
        if (!cancelled) setHealthSummary(summary as HealthSummary);
      })
      .catch(() => {
        if (!cancelled) setHealthSummary(null);
      });
    loadOps().catch((err) => {
      if (!cancelled)
        setError((err as { message?: string })?.message || "Couldn't load Needs you.");
    });
    return () => {
      cancelled = true;
    };
  }, [loadOps]);

  useEffect(() => {
    if (!liveOn) {
      setLiveChannelsStatus(null);
      return undefined;
    }
    let cancelled = false;
    getLiveChannelsStatus()
      .then((status) => {
        if (!cancelled) setLiveChannelsStatus(status);
      })
      .catch(() => {
        if (!cancelled) setLiveChannelsStatus(null);
      });
    return () => {
      cancelled = true;
    };
  }, [liveOn]);

  const movieCount = Number(libraryStats?.movies) || 0;
  const showCount = Number(libraryStats?.shows) || 0;
  const totalTitles = movieCount + showCount;
  const playingTotal = healthSummary?.playing?.total ?? 0;
  const playingSub = healthSummary?.playing
    ? playingSentence(healthSummary.playing)
    : "Checking streams";
  const channelCount = Number(liveChannelsStatus?.channel_count) || 0;
  const most = watch?.most_watched;
  const daily = Array.isArray(watch?.daily_hours) ? watch.daily_hours : [];
  const dailyMax = Math.max(0.1, ...daily.map((n) => Number(n) || 0));

  async function dismissRow(row: NeedsYouRow) {
    if (busy) return;
    setBusy(row.id);
    try {
      await dismissAdminAttention(row.id);
      await loadOps();
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn't dismiss that row.");
    } finally {
      setBusy("");
    }
  }

  async function declineAll() {
    const ok = await confirm({
      title: "Decline every join request?",
      body: "Everyone waiting is declined. They can ask again later.",
      confirmLabel: "Decline all",
      danger: true,
    });
    if (!ok) return;
    setBusy("decline-all");
    try {
      await denyAllAccessRequests();
      await loadOps();
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn't decline those requests.");
    } finally {
      setBusy("");
    }
  }

  const serverTone =
    healthSummary?.server?.status === "attention" ? "warn" : healthSummary ? "ok" : "mut";
  const arrivals = healthSummary?.arrivals;
  const arrivalsTone =
    arrivals?.status === "healthy" ? "ok" : arrivals?.status === "warn" ? "warn" : "mut";
  const backup = healthSummary?.backup;
  const liveLabel = liveOn ? (channelCount ? `${channelCount} on air` : "On") : "Off";

  return (
    <div data-testid="admin-overview-page">
      {modal}
      <FinishSetupCard />
      <section className="olp-hc" aria-label="Household summary" data-testid="admin-overview-stats">
        <Link to="/admin/system/health" className="olp-stat" data-testid="overview-stat-playing">
          <span className="olp-stat-label">Playing now</span>
          <span className="olp-stat-value">{playingTotal}</span>
          <span className="olp-stat-sub">{playingSub}</span>
        </Link>

        <div className="olp-stat" data-testid="overview-stat-week">
          <span className="olp-stat-label">This week</span>
          <span className="olp-stat-value">{watch ? `${hoursLabel(watch.hours_7d)} h` : "—"}</span>
          <span className="olp-stat-sub" data-testid="overview-most-watched-row">
            {most?.title
              ? `Most watched: ${most.title} · ${hoursLabel(most.hours)} h`
              : "Hours watched this week"}
          </span>
          {daily.length ? (
            <span className="home-hours-bars" data-testid="home-hours-14d" aria-hidden="true">
              {daily.map((hours, index) => (
                <i
                  key={index}
                  style={{ height: `${Math.max(8, ((Number(hours) || 0) / dailyMax) * 100)}%` }}
                />
              ))}
            </span>
          ) : null}
        </div>

        <Link to="/admin/library/plex" className="olp-stat" data-testid="overview-stat-library">
          <span className="olp-stat-label">Library</span>
          <span className="olp-stat-value">
            {totalTitles > 0 ? totalTitles.toLocaleString() : "—"}
          </span>
          <span className="olp-stat-sub">
            {totalTitles > 0
              ? `${movieCount.toLocaleString()} movies · ${showCount.toLocaleString()} shows`
              : "Connect Plex to index"}
          </span>
        </Link>

        <Link to="/admin/live/channels" className="olp-stat" data-testid="overview-stat-live">
          <span className="olp-stat-label">Live</span>
          <span className="olp-stat-value">{liveOn ? channelCount : "Off"}</span>
          <span className="olp-stat-sub">
            {liveOn
              ? channelCount === 1
                ? "1 channel · on air"
                : `${channelCount} channels · on air`
              : "Turn on in Live"}
          </span>
        </Link>
      </section>

      <section
        className="config-section owner-ops-attention"
        data-testid="owner-needs-attention"
        aria-labelledby="owner-needs-attention-title"
      >
        <h2 id="owner-needs-attention-title">Needs you</h2>
        {error ? (
          <p className="wizard-note" role="status" data-testid="owner-ops-error">
            {error}
          </p>
        ) : !needsYou ? (
          <p className="wizard-note">Checking the household…</p>
        ) : needsYou.length ? (
          <ul className="owner-ops-list" data-testid="owner-needs-attention-list">
            {needsYou.map((row) => (
              <li
                key={row.id}
                className={`owner-ops-row severity-${row.severity}`}
                data-testid={`needs-you-${row.id}`}
              >
                <div className="owner-ops-row-text">
                  <span className="owner-ops-row-title">
                    {row.title}
                    {row.count > 1 ? <span className="home-needs-count">{row.count}</span> : null}
                  </span>
                  <span className="owner-ops-row-detail">{row.detail}</span>
                </div>
                <div className="owner-ops-row-actions">
                  {row.bulk?.includes("decline_all") ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid="needs-you-decline-all"
                      disabled={Boolean(busy)}
                      onClick={() => void declineAll()}
                    >
                      Decline all
                    </Button>
                  ) : null}
                  <Link
                    className="btn btn-secondary btn-sm owner-ops-open"
                    to={row.to}
                    data-testid={`needs-attention-open-${row.id}`}
                  >
                    Open
                  </Link>
                  <Button
                    variant="secondary"
                    size="sm"
                    data-testid={`needs-you-dismiss-${row.id}`}
                    disabled={Boolean(busy)}
                    onClick={() => void dismissRow(row)}
                  >
                    Dismiss
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="wizard-note">Nothing needs you right now.</p>
        )}
      </section>

      <section
        className="home-health-strip"
        data-testid="home-health-strip"
        aria-label="Household health"
      >
        <Link
          to="/admin/system/health"
          className="home-health-pill"
          data-testid="home-health-server"
        >
          <span>Server</span>
          <StatusPill tone={serverTone}>
            {healthSummary?.server?.status === "attention"
              ? "Needs a look"
              : healthSummary
                ? "Healthy"
                : "Checking"}
          </StatusPill>
          <span className="home-health-detail">
            {healthSummary?.server?.version || appVersion || "—"}
            {healthSummary?.server?.uptime_s != null
              ? ` · ${formatUptime(healthSummary.server.uptime_s)}`
              : ""}
          </span>
        </Link>
        <Link
          to="/admin/system/health"
          className="home-health-pill"
          data-testid="home-health-playback"
        >
          <span>Playback</span>
          <StatusPill tone={playingTotal ? "ok" : "mut"}>
            {playingTotal ? `${playingTotal} playing` : "Idle"}
          </StatusPill>
          <span className="home-health-detail">{playingSub}</span>
        </Link>
        <Link to="/admin/live/channels" className="home-health-pill" data-testid="home-health-live">
          <span>Live</span>
          <StatusPill tone={liveOn ? "ok" : "mut"}>{liveLabel}</StatusPill>
          <span className="home-health-detail">
            {healthSummary?.antenna
              ? antennaHealthLine(healthSummary.antenna) || liveLabel
              : liveLabel}
          </span>
        </Link>
        <Link
          to="/admin/library/arrivals"
          className="home-health-pill"
          data-testid="home-health-arrivals"
        >
          <span>Arrivals</span>
          <StatusPill tone={arrivalsTone}>
            {arrivals?.status === "healthy"
              ? "Healthy"
              : arrivals?.status === "warn"
                ? "Quiet"
                : "Not set up"}
          </StatusPill>
          <span className="home-health-detail">
            {arrivalsHealthLine(arrivals).replace(/^Arrivals:\s*/i, "")}
          </span>
        </Link>
        <Link
          to="/admin/system/health#health-backups"
          className="home-health-pill"
          data-testid="home-health-backups"
        >
          <span>Backups</span>
          <StatusPill tone={backup ? "ok" : "warn"}>{backup ? "Last copy" : "None yet"}</StatusPill>
          <span className="home-health-detail">
            {backup ? formatBackupWhen(backup.latest_at) : "No backup on this server yet"}
          </span>
        </Link>
      </section>
    </div>
  );
}
