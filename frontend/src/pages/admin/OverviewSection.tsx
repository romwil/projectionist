import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getAdminHealthSummary, getLiveChannelsStatus } from "../../api/client";
import Button from "../../components/Button";
import InlineAlert from "../../components/InlineAlert";
import StatusPill from "../../components/kit/StatusPill";
import OwnerOpsOverview from "../../components/OwnerOpsOverview";
import SectionHelp from "../../components/SectionHelp";
import { buildHouseholdHealthChips } from "../../lib/householdHealth.js";
import { buildPulseStats } from "../../lib/exploreFeeds.js";
import {
  arrivalsHealthLine,
  formatBackupWhen,
  formatBytes,
  formatUptime,
  playingSentence,
  type HealthSummary,
} from "../../lib/healthSummary";
import { liveOnboardingTip, liveOverviewLine } from "../../lib/liveChannelsCopy.js";
import { LiveJobRail } from "./LiveChannelsParts";

/**
 * Admin Overview — board layout (design/boards/settings-admin/admin-overview.html):
 * four-stat strip, Needs you + Household health + Keep it safe on the left,
 * Library pulse + At a glance on the right.
 */
type OverviewSectionProps = { [key: string]: any };

export default function OverviewSection({
  libraryHealth,
  libraryStats,
  verification,
  settings,
  sections,
  featureFlags,
  appVersion,
  setShowWizard,
  handleExportMyTaste,
  exportingTaste,
  handleDownloadAdminSnapshot,
  exportingSnapshot,
  actionAlert,
}: OverviewSectionProps) {
  const liveOn = Boolean(settings?.features?.live_channels_enabled);
  const [backupAcknowledged, setBackupAcknowledged] = useState(false);
  const [liveChannelsStatus, setLiveChannelsStatus] = useState<any | null>(null);
  const [healthSummary, setHealthSummary] = useState<HealthSummary | null>(null);

  useEffect(() => {
    let cancelled = false;
    getAdminHealthSummary()
      .then((summary) => {
        if (!cancelled) setHealthSummary(summary as HealthSummary);
      })
      .catch(() => {
        if (!cancelled) setHealthSummary(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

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

  const tip = liveOnboardingTip({
    liveEnabled: liveOn,
    libraryMapped: sections.length > 0,
    syncHealthy: Boolean(libraryStats?.last_sync),
  });

  const pulseStats = buildPulseStats(libraryStats, libraryHealth);
  const movieCount = Number(libraryStats?.movies) || 0;
  const showCount = Number(libraryStats?.shows) || 0;
  const totalTitles = movieCount + showCount;
  const playingTotal = healthSummary?.playing?.total ?? 0;
  const playingSub = healthSummary?.playing
    ? playingSentence(healthSummary.playing)
    : "Checking streams";
  const channelCount = Number(liveChannelsStatus?.channel_count) || 0;

  const backupDesc = healthSummary?.backup
    ? `Last: ${formatBackupWhen(healthSummary.backup.latest_at)} · ${formatBytes(healthSummary.backup.size_bytes)} · ${healthSummary.backup.kept} kept`
    : "Includes every member's chats, watch history, settings, and library database.";

  const arrivals = healthSummary?.arrivals;
  const arrivalsTone =
    arrivals?.status === "healthy" ? "ok" : arrivals?.status === "warn" ? "warn" : "mut";
  const arrivalsLabel =
    arrivals?.status === "healthy"
      ? "Healthy"
      : arrivals?.status === "warn"
        ? "Quiet"
        : "Not set up";

  const serverVersion = healthSummary?.server?.version || appVersion || "—";
  const serverParts = [serverVersion];
  if (healthSummary?.server?.uptime_s != null) {
    serverParts.push(formatUptime(healthSummary.server.uptime_s));
  }
  if (healthSummary?.disk) {
    serverParts.push(`disk ${Math.round(healthSummary.disk.used_percent)}%`);
  }
  const serverTone =
    healthSummary?.server?.status === "attention" ? "warn" : healthSummary ? "ok" : "mut";
  const serverLabel =
    healthSummary?.server?.status === "attention"
      ? "Needs a look"
      : healthSummary
        ? "Healthy"
        : "Checking";

  return (
    <div data-testid="admin-overview-page">
      <section className="olp-hc" aria-label="Household summary" data-testid="admin-overview-stats">
        <Link to="/admin/health" className="olp-stat" data-testid="overview-stat-playing">
          <span className="olp-stat-label">Playing now</span>
          <span className="olp-stat-value">{playingTotal}</span>
          <span className="olp-stat-sub">{playingSub}</span>
        </Link>

        <div className="olp-stat" data-testid="overview-stat-week">
          <span className="olp-stat-label">This week</span>
          <span className="olp-stat-value">—</span>
          <span className="olp-stat-sub">Weekly watch hours · Coming soon</span>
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

        <Link to="/admin/live-channels" className="olp-stat" data-testid="overview-stat-live">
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

      <div className="olp-g2 olp-overview-grid">
        <div className="olp-stack">
          <OwnerOpsOverview onOpenWizard={setShowWizard ? () => setShowWizard(true) : undefined}>
            <section
              className="config-section owner-health-hero"
              data-testid="household-health-hero"
            >
              <div className="dashboard-header owner-health-hero-head">
                <div>
                  <p className="eyebrow">At a glance</p>
                  <h2 className="dash-title">
                    Household health{" "}
                    <SectionHelp glossaryKey="Setup" testId="household-health-help" />
                  </h2>
                  <p className="wizard-note">
                    Is everything ready for movie night? Plex, your library, and Live at a glance.
                  </p>
                </div>
                <a
                  href="#setup-checklist"
                  className="btn-link ghost"
                  data-testid="stewardship-checklist-link"
                >
                  Setup checklist
                </a>
              </div>
              <div className="owner-health-grid" data-testid="household-health-grid">
                {buildHouseholdHealthChips({
                  libraryHealth,
                  libraryStats,
                  plexConnected: Boolean(verification.plex || settings?.plex_token_set),
                  sectionsCount: sections.length,
                  liveEnabled: Boolean(settings?.features?.live_channels_enabled),
                  liveReady: Boolean(featureFlags?.features?.live_channels_ready),
                  stationCount: channelCount,
                }).map((chip) => (
                  <Link
                    key={chip.id}
                    to={chip.to}
                    className={`owner-health-tile tone-${chip.tone}`}
                    data-testid={`household-health-chip-${chip.id}`}
                  >
                    <span className="owner-health-tile-value">{chip.value}</span>
                    <span className="owner-health-tile-label">{chip.label}</span>
                    <span className="owner-health-tile-detail">{chip.detail}</span>
                  </Link>
                ))}
              </div>
            </section>
          </OwnerOpsOverview>

          <section className="olp-card" data-testid="admin-overview-keep-safe">
            <p className="olp-ch">Keep it safe</p>

            <div className="olp-row" id="admin-backup-snapshot" data-testid="admin-backup-snapshot">
              <div className="olp-row-copy">
                <p className="olp-row-title">Full household backup</p>
                <p className="olp-row-desc">{backupDesc}</p>
                <label className="olp-backup-ack" data-testid="admin-backup-snapshot-ack">
                  <input
                    type="checkbox"
                    checked={backupAcknowledged}
                    onChange={(event) => setBackupAcknowledged(event.target.checked)}
                  />
                  <span>I&apos;ll store this like a password vault.</span>
                </label>
                <InlineAlert
                  type={actionAlert?.area === "admin-snapshot" ? actionAlert.type : null}
                  message={actionAlert?.area === "admin-snapshot" ? actionAlert.message : null}
                />
              </div>
              <div className="olp-row-actions">
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="admin-backup-snapshot-button"
                  onClick={handleDownloadAdminSnapshot}
                  disabled={exportingSnapshot || !backupAcknowledged}
                >
                  {exportingSnapshot ? "Preparing…" : "Back up now"}
                </Button>
              </div>
            </div>

            <div className="olp-row" data-testid="admin-backup-offsite-link">
              <div className="olp-row-copy">
                <p className="olp-row-title">Off-box copy</p>
                <p className="olp-row-desc">
                  The daily backup can also be copied to another disk. That setting lives on{" "}
                  <Link to="/admin/system/health#admin-backup-offsite">System → Health</Link>.
                </p>
              </div>
            </div>

            <div className="olp-row" data-testid="my-taste-export">
              <div className="olp-row-copy">
                <p className="olp-row-title">Export your taste data</p>
                <p className="olp-row-desc">
                  Download your ratings, lists, preferences, and reviews as JSON.
                </p>
                <InlineAlert
                  type={actionAlert?.area === "taste-export" ? actionAlert.type : null}
                  message={actionAlert?.area === "taste-export" ? actionAlert.message : null}
                />
              </div>
              <div className="olp-row-actions">
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid="my-taste-export-button"
                  onClick={handleExportMyTaste}
                  disabled={exportingTaste}
                >
                  {exportingTaste ? "Preparing…" : "Export"}
                </Button>
              </div>
            </div>
          </section>
        </div>

        <div className="olp-stack">
          <section className="olp-card" data-testid="admin-library-pulse">
            <p className="olp-ch">Library pulse</p>
            {pulseStats.length ? (
              <div className="olp-pulse-grid">
                {pulseStats.map((stat: any) => (
                  <div key={stat.label} className="olp-pulse-tile">
                    <span className="olp-pulse-value">{stat.value}</span>
                    <span className="olp-pulse-label">{stat.label}</span>
                    {stat.detail ? <span className="olp-pulse-detail">{stat.detail}</span> : null}
                  </div>
                ))}
              </div>
            ) : null}
            <div className="olp-row" data-testid="overview-pulse-daily-coming-soon">
              <div className="olp-row-copy">
                <p className="olp-row-title">Hours watched, last 14 days</p>
                <p className="olp-row-desc">Daily watch-time chart across household members.</p>
              </div>
              <span className="olp-coming-soon">Coming soon</span>
            </div>
          </section>

          <section className="olp-card" data-testid="admin-overview-glance">
            <p className="olp-ch">At a glance</p>

            <div className="olp-row" data-testid="overview-most-watched-row">
              <div className="olp-row-copy">
                <p className="olp-row-title">Most watched this week</p>
                <p className="olp-row-desc">Top title and hours watched across members.</p>
              </div>
              <span className="olp-coming-soon">Coming soon</span>
            </div>

            <div className="olp-row" data-testid="overview-arrivals-row">
              <div className="olp-row-copy">
                <p className="olp-row-title">Arrivals</p>
                <p className="olp-row-desc">
                  {arrivalsHealthLine(arrivals).replace(/^Arrivals:\s*/i, "")}
                </p>
              </div>
              <StatusPill tone={arrivalsTone}>{arrivalsLabel}</StatusPill>
            </div>

            <div className="olp-row" data-testid="overview-server-row">
              <div className="olp-row-copy">
                <p className="olp-row-title">Server</p>
                <p className="olp-row-desc">{serverParts.join(" · ")}</p>
              </div>
              <StatusPill tone={serverTone}>{serverLabel}</StatusPill>
            </div>

            {liveOn || tip ? (
              <div className="olp-row" data-testid="live-channels-overview-echo">
                <div className="olp-row-copy">
                  <p className="olp-row-title">{liveOn ? "Live" : tip?.title}</p>
                  <p className="olp-row-desc" data-testid="live-channels-overview-health">
                    {liveOn ? liveOverviewLine(liveChannelsStatus) : tip?.body}
                  </p>
                  {liveOn ? <LiveJobRail job={liveChannelsStatus?.job} compact /> : null}
                </div>
                <div className="olp-row-actions">
                  {liveOn ? (
                    <Link
                      to="/admin/live-channels"
                      className="btn-link ghost"
                      data-testid="live-overview-open"
                    >
                      Open Live
                    </Link>
                  ) : tip ? (
                    <Link
                      to={tip.ctaTo}
                      className="btn-link ghost"
                      data-testid="live-onboarding-cta"
                    >
                      {tip.ctaLabel}
                    </Link>
                  ) : null}
                </div>
              </div>
            ) : null}
          </section>
        </div>
      </div>
    </div>
  );
}
