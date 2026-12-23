import { useCallback, useEffect, useMemo, useState } from "react";
import {
  approveStagedAugmentation,
  getKnowledgeOpsSummary,
  getKnowledgeOpsTaxonomyRegistry,
  getKnowledgeOpsTelemetryTopEvents,
  getKnowledgeOpsTelemetryTrend,
  listStagedAugmentations,
  rejectStagedAugmentation,
  setKnowledgeOpsTrickplay,
} from "../api/client";
import SectionHelp from "../components/SectionHelp";
import SettingsPanel from "../components/settings/SettingsPanel";
import SettingsToggle from "../components/settings/SettingsToggle";
import {
  buildKnowledgeCoverageRows,
  embeddingCoverageLabel,
  summarizeKnowledgeCoverage,
} from "../lib/knowledgeCoverage.js";
import { formatTrickplayBytes } from "../lib/trickplay";
import {
  actDescriptionForStagedItem,
  actLabelForStagedItem,
  canActOnStagedItem,
  retrievalFailureSummary,
  stagedItemDisplayTitle,
} from "../lib/knowledgeOpsActions.js";
import {
  knowledgeEventDisplayName,
  knowledgeGapDisplayName,
  knowledgeTaskDisplayName,
} from "../lib/knowledgeOpsDisplay.js";

const TABS = [
  { id: "taxonomy", label: "Name mappings" },
  { id: "demand", label: "Requested details" },
  { id: "coverage", label: "Couldn't fill in" },
  { id: "activity", label: "Activity" },
  { id: "all", label: "All exceptions" },
];

const TASK_FILTERS = {
  taxonomy: "facet_taxonomy_audit",
  demand: "entity_memory_enrichment",
  coverage: "coverage_deficit_audit",
  all: null,
};

function formatRate(rate: any) {
  if (rate == null || Number.isNaN(Number(rate))) return "—";
  return `${Math.round(Number(rate) * 100)}%`;
}

/** Props for FunnelBar. `any` = API/handler bags until Wave 4 client generics. */
type FunnelBarProps = {
  label?: React.ReactNode;
  value?: number;
  max?: any;
  accent?: string;
};

function FunnelBar({ label, value, max, accent }: FunnelBarProps) {
  const pct = max > 0 ? Math.max(4, Math.round(((value as any) / max) * 100)) : 0;
  return (
    <div className="knowledge-ops-funnel-step" data-testid={`knowledge-ops-funnel-${label}`}>
      <div className="knowledge-ops-funnel-label">
        <span>{label}</span>
        <strong>{value}</strong>
      </div>
      <div className="knowledge-ops-funnel-track">
        <div
          className="knowledge-ops-funnel-fill"
          style={{ width: `${pct}%`, background: accent || "var(--accent)" }}
        />
      </div>
    </div>
  );
}

/** Props for SummaryStrip. `any` = API/handler bags until Wave 4 client generics. */
type SummaryStripProps = {
  summary?: any;
  loading?: boolean;
};

function SummaryStrip({ summary, loading }: SummaryStripProps) {
  if (loading) {
    return <p className="status status-secondary" data-testid="knowledge-ops-summary-loading">Loading summary…</p>;
  }
  if (!summary) return null;
  const funnel = summary.funnel || {};
  return (
    <section className="knowledge-ops-summary" data-testid="knowledge-ops-summary">
      <div className="knowledge-ops-stat-grid">
        <div className="dash-stat-card" data-testid="knowledge-ops-stat-facet-pending">
          <span className="dash-stat-value">{summary.pending_facet_candidates ?? 0}</span>
          <span className="dash-stat-label">Name mappings to review</span>
        </div>
        <div className="dash-stat-card" data-testid="knowledge-ops-stat-all-pending">
          <span className="dash-stat-value">{summary.pending_all_augmentations ?? 0}</span>
          <span className="dash-stat-label">Pending exceptions</span>
        </div>
        <div className="dash-stat-card" data-testid="knowledge-ops-stat-signals-7d">
          <span className="dash-stat-value">{summary.signals_7d ?? 0}</span>
          <span className="dash-stat-label">Findings (7d)</span>
        </div>
        <div className="dash-stat-card" data-testid="knowledge-ops-stat-signals-30d">
          <span className="dash-stat-value">{summary.signals_30d ?? 0}</span>
          <span className="dash-stat-label">Findings (30d)</span>
        </div>
        <div className="dash-stat-card" data-testid="knowledge-ops-stat-approve-rate">
          <span className="dash-stat-value">{formatRate(summary.approve_rate_30d)}</span>
          <span className="dash-stat-label">Saved (30d)</span>
        </div>
        <div className="dash-stat-card" data-testid="knowledge-ops-stat-reject-rate">
          <span className="dash-stat-value">{formatRate(summary.reject_rate_30d)}</span>
          <span className="dash-stat-label">Dismissed (30d)</span>
        </div>
      </div>
      <div className="knowledge-ops-funnel" data-testid="knowledge-ops-funnel">
        <h3 className="knowledge-ops-section-title">Review progress</h3>
        <FunnelBar label="noticed" value={funnel.observed ?? 0} max={funnel.observed ?? 1} />
        <FunnelBar
          label="ready for review"
          value={funnel.at_threshold ?? 0}
          max={funnel.observed ?? 1}
        />
        <FunnelBar
          label="waiting"
          value={funnel.staged_pending ?? 0}
          max={funnel.observed ?? 1}
        />
        <FunnelBar
          label="saved"
          value={funnel.staged_approved ?? 0}
          max={funnel.observed ?? 1}
          accent="var(--success, #6bcf7f)"
        />
        <FunnelBar
          label="dismissed"
          value={funnel.staged_rejected ?? 0}
          max={funnel.observed ?? 1}
          accent="var(--muted)"
        />
      </div>
    </section>
  );
}

/** Props for Sparkline. `any` = API/handler bags until Wave 4 client generics. */
type SparklineProps = {
  series?: any;
};

function Sparkline({ series }: SparklineProps) {
  const points = useMemo(() => {
    const byDay = {};
    for (const row of series || []) {
      const day = row.day;
      (byDay as any)[day] = ((byDay as any)[day] || 0) + Number(row.signal_volume || 0);
    }
    const days = Object.keys(byDay).sort();
    const values = days.map((d) => (byDay as any)[d]);
    const max = Math.max(...values, 1);
    return values.map((v, i) => ({
      x: values.length <= 1 ? 50 : (i / (values.length - 1)) * 100,
      y: 100 - (v / max) * 100,
      v,
    }));
  }, [series]);

  if (!points.length) {
    return <p className="status status-secondary">No signal trend yet.</p>;
  }

  const path = points.map((p, i) => `${i === 0 ? "M" : "L"} ${p.x} ${p.y}`).join(" ");
  return (
    <svg
      className="knowledge-ops-sparkline"
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      data-testid="knowledge-ops-sparkline"
      aria-hidden="true"
    >
      <path d={path} fill="none" stroke="var(--accent)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Props for ContextPanel. `any` = API/handler bags until Wave 4 client generics. */
type ContextPanelProps = {
  item?: any;
  onClose?: (...args: any[]) => void;
};

function ContextPanel({ item, onClose }: ContextPanelProps) {
  if (!item) return null;
  const candidate = item.candidate || {};
  const isFacet = item.target_entity_type === "facet";
  const displayTitle = stagedItemDisplayTitle(item);
  return (
    <aside className="knowledge-ops-context" data-testid="knowledge-ops-context">
      <div className="knowledge-ops-context-header">
        <h3>Candidate context</h3>
        <button type="button" className="ghost" onClick={onClose} data-testid="knowledge-ops-context-close">
          Close
        </button>
      </div>
      <dl className="knowledge-ops-context-list">
        <div>
          <dt>Task</dt>
          <dd>{knowledgeTaskDisplayName(item.task_name)}</dd>
        </div>
        <div>
          <dt>Priority</dt>
          <dd>{item.priority_tier}</dd>
        </div>
        {displayTitle ? (
          <div>
            <dt>Title</dt>
            <dd>{displayTitle}</dd>
          </div>
        ) : null}
        <div>
          <dt>Library item</dt>
          <dd>
            {item.target_entity_type}:{item.target_entity_id}
          </dd>
        </div>
        {candidate.alias && candidate.alias !== displayTitle ? (
          <div>
            <dt>Unrecognized name</dt>
            <dd>{candidate.alias}</dd>
          </div>
        ) : null}
        {candidate.suggested_concept_id ? (
          <div>
            <dt>Suggested known group</dt>
            <dd>{candidate.suggested_concept_id}</dd>
          </div>
        ) : null}
        {candidate.suggested_canonical_name ? (
          <div>
            <dt>Suggested TMDB name</dt>
            <dd>{candidate.suggested_canonical_name}</dd>
          </div>
        ) : null}
        {candidate.context_source ? (
          <div>
            <dt>Source</dt>
            <dd>{candidate.context_source}</dd>
          </div>
        ) : null}
        {candidate.deficit_kind ? (
          <div>
            <dt>Missing</dt>
            <dd>{knowledgeGapDisplayName(candidate.deficit_kind)}</dd>
          </div>
        ) : null}
        {candidate.reason ? (
          <div>
            <dt>Why</dt>
            <dd>{candidate.reason}</dd>
          </div>
        ) : null}
        {retrievalFailureSummary(item) ? (
          <div>
            <dt>Why it is here</dt>
            <dd>{retrievalFailureSummary(item)}</dd>
          </div>
        ) : null}
        {candidate.name && candidate.name !== displayTitle ? (
          <div>
            <dt>Name</dt>
            <dd>{candidate.name}</dd>
          </div>
        ) : null}
        {candidate.overlay_path || candidate.promoted_concept_id ? (
          <div>
            <dt>Saved mapping</dt>
            <dd>{candidate.promoted_concept_id || "Saved"}</dd>
          </div>
        ) : null}
        {candidate.action || candidate.act_result?.action ? (
          <div>
            <dt>Last action</dt>
            <dd>{candidate.action || candidate.act_result?.action}</dd>
          </div>
        ) : null}
        {canActOnStagedItem(item) ? (
          <div>
            <dt>Act</dt>
            <dd>{actDescriptionForStagedItem(item)}</dd>
          </div>
        ) : !isFacet ? (
          <div>
            <dt>Note</dt>
            <dd>Reject clears this exception without side effects.</dd>
          </div>
        ) : null}
      </dl>
    </aside>
  );
}

/** Props for StagedRow. `any` = API/handler bags until Wave 4 client generics. */
type StagedRowProps = {
  item?: any;
  busyId?: string;
  overrides?: any;
  onSelect?: (...args: any[]) => void;
  onApprove?: (...args: any[]) => void;
  onReject?: (...args: any[]) => void;
  patchOverride?: any;
  overrideFor?: any;
  selected?: any;
};

function StagedRow({
  item,
  busyId,
  overrides,
  onSelect,
  onApprove,
  onReject,
  patchOverride,
  overrideFor,
  selected,
}: StagedRowProps) {
  const candidate = item.candidate || {};
  const suggested =
    candidate.suggested_concept_id || candidate.suggested_canonical_name || "";
  const pending = item.status === "pending";
  const isFacet = item.target_entity_type === "facet";
  const actLabel = actLabelForStagedItem(item);
  const actDescription = actDescriptionForStagedItem(item);
  const title = stagedItemDisplayTitle(item) || "Untitled";
  return (
    <li>
      <article
        className={`review-prompt-card knowledge-ops-row${selected ? " is-selected" : ""}`}
        data-testid={`taxonomy-row-${item.id}`}
        onClick={() => onSelect?.(item)}
        onKeyDown={(event) => {
          if (event.key === "Enter" || event.key === " ") onSelect?.(item);
        }}
        role="button"
        tabIndex={0}
      >
        <strong>
          {title}
          {candidate.hit_count != null ? ` · ${candidate.hit_count} hits` : ""}
        </strong>
        <p>
          {knowledgeTaskDisplayName(item.task_name)}
          {candidate.deficit_kind
            ? ` · ${knowledgeGapDisplayName(candidate.deficit_kind)}`
            : ""}
          {" · confidence "}
          {(Number(item.confidence_score) || 0).toFixed(2)}
          {suggested ? ` · suggested ${suggested}` : ""}
        </p>
        {retrievalFailureSummary(item) ? (
          <p className="status status-secondary" data-testid={`taxonomy-failure-${item.id}`}>
            Why it is here: {retrievalFailureSummary(item)}
          </p>
        ) : null}
        <small>
          {item.status}
          {candidate.context_source ? ` · ${candidate.context_source}` : ""}
          {item.created_at ? ` · ${new Date(item.created_at).toLocaleString()}` : ""}
        </small>
        {pending ? (
          <div className="media-issue-actions" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
            {isFacet ? (
              <>
                <label className="tag-sort-control">
                  <span>Known group ID</span>
                  <input
                    type="text"
                    placeholder={candidate.suggested_concept_id || "science_fiction"}
                    value={overrideFor(item.id).concept_id}
                    onChange={(event) =>
                      patchOverride(item.id, { concept_id: event.target.value })
                    }
                    onClick={(event) => event.stopPropagation()}
                    data-testid={`taxonomy-concept-${item.id}`}
                  />
                </label>
                <label className="tag-sort-control">
                  <span>Or standard genre name</span>
                  <input
                    type="text"
                    placeholder={candidate.suggested_canonical_name || "Science Fiction"}
                    value={overrideFor(item.id).canonical_name}
                    onChange={(event) =>
                      patchOverride(item.id, { canonical_name: event.target.value })
                    }
                    onClick={(event) => event.stopPropagation()}
                    data-testid={`taxonomy-canonical-${item.id}`}
                  />
                </label>
                <button
                  type="button"
                  disabled={busyId === item.id}
                  onClick={(event) => {
                    event.stopPropagation();
                    onApprove?.(item);
                  }}
                  data-testid={`taxonomy-approve-${item.id}`}
                >
                  Save mapping
                </button>
              </>
            ) : actLabel ? (
              <button
                type="button"
                disabled={busyId === item.id}
                title={actDescription}
                onClick={(event) => {
                  event.stopPropagation();
                  onApprove?.(item);
                }}
                data-testid={`taxonomy-act-${item.id}`}
              >
                {actLabel}
              </button>
            ) : null}
            <button
              type="button"
              className="ghost"
              disabled={busyId === item.id}
              onClick={(event) => {
                event.stopPropagation();
                onReject?.(item);
              }}
              data-testid={`taxonomy-reject-${item.id}`}
            >
              Reject
            </button>
          </div>
        ) : null}
      </article>
    </li>
  );
}

/**
 * Admin → Library knowledge: activity, queued reviews, and saved name mappings.
 * Route and backend identifiers stay stable; only owner-facing copy is translated.
 */
export default function StagedAugmentationsPage() {
  const [tab, setTab] = useState("taxonomy");
  const [statusFilter, setStatusFilter] = useState("pending");
  const [summary, setSummary] = useState<any | null>(null);
  const [registry, setRegistry] = useState<any | null>(null);
  const [trend, setTrend] = useState<any[]>([]);
  const [topEvents, setTopEvents] = useState<any[]>([]);
  const [items, setItems] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busyId, setBusyId] = useState<any | null>(null);
  const [trickplayBusy, setTrickplayBusy] = useState(false);
  const [overrides, setOverrides] = useState<any>({});

  const coverageRows = useMemo(
    () => buildKnowledgeCoverageRows(summary?.coverage),
    [summary?.coverage],
  );
  const coverageSummary = useMemo(
    () => summarizeKnowledgeCoverage(summary?.coverage),
    [summary?.coverage],
  );
  const coverageEmbedding = useMemo(
    () => embeddingCoverageLabel(summary?.coverage),
    [summary?.coverage],
  );

  const reloadSummary = useCallback(async () => {
    try {
      const [summaryData, registryData, trendData, topData] = await Promise.all([
        getKnowledgeOpsSummary(),
        getKnowledgeOpsTaxonomyRegistry(),
        getKnowledgeOpsTelemetryTrend({ days: 30 }),
        getKnowledgeOpsTelemetryTopEvents({ limit: 15 }),
      ]);
      setSummary(summaryData);
      setRegistry(registryData);
      setTrend(trendData?.series || []);
      setTopEvents(topData?.items || []);
    } catch (err: any) {
      setSummary(null);
      setError((err as { message?: string }).message || "Could not load library knowledge summary.");
    }
  }, []);

  const reloadItems = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const taskName = (TASK_FILTERS as any)[tab];
      const data = await listStagedAugmentations({
        status: statusFilter === "all" ? "all" : statusFilter,
        task_name: taskName || undefined,
        limit: 100,
      });
      setItems(data?.items || []);
    } catch (err: any) {
      setItems([]);
      setError((err as { message?: string }).message || "Could not load staged candidates.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, tab]);

  useEffect(() => {
    reloadSummary();
  }, [reloadSummary]);

  useEffect(() => {
    if (tab === "activity") return;
    reloadItems();
  }, [reloadItems, tab]);

  function overrideFor(id: any) {
    return overrides[id] || { concept_id: "", canonical_name: "" };
  }

  function patchOverride(id: any, patch: any) {
    setOverrides((prev: any) => ({
      ...prev,
      [id]: { ...overrideFor(id), ...patch },
    }));
  }

  async function handleApprove(item: any) {
    setBusyId(item.id);
    setFeedback("");
    try {
      const ov = overrideFor(item.id);
      const payload = {};
      if (ov.concept_id.trim()) (payload as any).concept_id = ov.concept_id.trim();
      if (ov.canonical_name.trim()) (payload as any).canonical_name = ov.canonical_name.trim();
      const result = await approveStagedAugmentation(item.id, payload);
      if (result?.acted?.action) {
        setFeedback("Knowledge refresh started.");
      } else if (result?.promoted?.alias) {
        const alias =
          result.promoted.alias ||
          stagedItemDisplayTitle(item) ||
          "name";
        setFeedback(`Saved “${alias}” as a recognized name.`);
      } else {
        setFeedback("Saved mapping.");
      }
      await Promise.all([reloadItems(), reloadSummary()]);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not save this mapping.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(item: any) {
    setBusyId(item.id);
    setFeedback("");
    try {
      await rejectStagedAugmentation(item.id);
      const label = stagedItemDisplayTitle(item) || "item";
      setFeedback(`Rejected “${label}”.`);
      if (selected?.id === item.id) setSelected(null);
      await Promise.all([reloadItems(), reloadSummary()]);
    } catch (err: any) {
      setError((err as { message?: string }).message || "Reject failed.");
    } finally {
      setBusyId(null);
    }
  }

  async function handleTrickplayToggle(nextEnabled: boolean) {
    setTrickplayBusy(true);
    setError("");
    setFeedback("");
    try {
      const nextTrickplay = await setKnowledgeOpsTrickplay(nextEnabled);
      setSummary((prev: any) => (prev ? { ...prev, trickplay: nextTrickplay } : { trickplay: nextTrickplay }));
      setFeedback(
        nextEnabled
          ? "Scrubber thumbnail generation turned on."
          : "Scrubber thumbnail generation turned off.",
      );
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not update scrubber thumbnail setting.");
    } finally {
      setTrickplayBusy(false);
    }
  }

  const topFacets = registry?.top_unresolved_facets || [];
  const trickplay = summary?.trickplay || null;
  const trickplayCovered = Number(trickplay?.covered_titles ?? 0);
  const trickplayTotal = Number(trickplay?.total_titles ?? 0);
  const trickplayBytes = formatTrickplayBytes(trickplay?.total_bytes ?? 0);
  const trickplayEnabled = trickplay ? Boolean(trickplay.enabled) : true;
  const trickplayQueued = Number(trickplay?.queued_count ?? 0);

  return (
    <div className="settings-stack knowledge-ops-page" data-testid="admin-taxonomy">
      <header className="klc-head">
        <div>
          <h1>Library knowledge</h1>
          <p className="klc-sub">
            The moods, tags and fixes the curator uses to understand the collection.
          </p>
        </div>
        <div className="klc-head-actions">
          <button type="button" className="ghost" disabled data-testid="knowledge-rebuild-btn">
            Rebuild knowledge
          </button>
          <span className="klc-coming-soon">Coming soon</span>
        </div>
      </header>

      {feedback ? (
        <p className="status status-success" data-testid="taxonomy-feedback">
          {feedback}
        </p>
      ) : null}
      {error ? (
        <p className="error" data-testid="taxonomy-error">
          {error}
        </p>
      ) : null}

      <div className="klc-g2" data-testid="knowledge-board-grid">
        <div className="klc-stack">
          <section className="klc-card" data-testid="knowledge-moods-card">
            <h2 className="klc-ch">
              Moods and tags · {registry?.registry?.alias_count ?? 0} in use
            </h2>
            <div className="klc-tags">
              {topFacets.length > 0 ? (
                topFacets.slice(0, 12).map((row: any) => (
                  <span key={row.entity_key} className="klc-tagc">
                    {row.entity_key} <i>{row.hit_count}</i>
                  </span>
                ))
              ) : (
                <>
                  <span className="klc-tagc">
                    Known groups <i>{registry?.registry?.concept_count ?? "—"}</i>
                  </span>
                  <span className="klc-tagc">
                    Built-in sets <i>{registry?.registry?.pack_count ?? "—"}</i>
                  </span>
                  <span className="klc-tagc">
                    Saved mappings <i>{registry?.registry?.overlay_alias_count ?? 0}</i>
                  </span>
                </>
              )}
            </div>
            <div className="klc-row">
              <div className="klc-row-copy">
                <p className="klc-row-title">Merge or rename</p>
                <p className="klc-row-desc">
                  Fold near-duplicates together; the curator learns the new name.
                </p>
              </div>
              <div className="klc-row-actions">
                <button
                  type="button"
                  className="ghost"
                  data-testid="knowledge-open-mappings"
                  onClick={() => {
                    setTab("taxonomy");
                    document
                      .getElementById("knowledge-review-workspace")
                      ?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                >
                  Open
                </button>
              </div>
            </div>
          </section>

          <section className="klc-card" data-testid="knowledge-ops-trickplay-panel">
            <h2 className="klc-ch">Rebuilding &amp; thumbnails</h2>
            <div className="klc-row">
              <div className="klc-row-copy">
                <p className="klc-row-title">Scrubber thumbnails</p>
                <p className="klc-row-desc" data-testid="knowledge-ops-trickplay-coverage">
                  <strong>
                    {trickplayCovered} of {trickplayTotal} titles
                  </strong>{" "}
                  covered · {trickplayBytes} on disk
                  {trickplayQueued > 0 ? ` · ${trickplayQueued} waiting` : ""}
                </p>
              </div>
              <div className="klc-row-actions">
                <SettingsToggle
                  checked={trickplayEnabled}
                  disabled={trickplayBusy || !summary}
                  onChange={(next) => void handleTrickplayToggle(next)}
                  label="Generate scrubber thumbnails while idle"
                  help="Never runs while anyone is watching or transcoding."
                  testId="knowledge-ops-trickplay-toggle"
                  id="knowledge-ops-trickplay-switch"
                />
              </div>
            </div>
            <div className="klc-row">
              <div className="klc-row-copy">
                <p className="klc-row-title">Rebuild new titles nightly</p>
                <p className="klc-row-desc">Only titles added since the last run.</p>
              </div>
              <div className="klc-row-actions">
                <span className="klc-coming-soon">Coming soon</span>
              </div>
            </div>
          </section>
        </div>

        <section className="klc-card" data-testid="knowledge-waiting-card">
          <h2 className="klc-ch">
            Waiting for review · {summary?.pending_all_augmentations ?? items.length}
          </h2>
          <div className="klc-tbl-wrap">
            <table className="klc-tbl">
              <thead>
                <tr>
                  <th>Suggestion</th>
                  <th style={{ textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.length === 0 ? (
                  <tr>
                    <td colSpan={2} className="klc-muted">
                      Nothing waiting for review right now.
                    </td>
                  </tr>
                ) : (
                  items.slice(0, 6).map((item: any) => (
                    <tr key={item.id}>
                      <td>
                        <strong>{stagedItemDisplayTitle(item) || "Suggestion"}</strong>
                        <div className="klc-muted">
                          {actDescriptionForStagedItem(item) || knowledgeTaskDisplayName(item.task_type)}
                        </div>
                      </td>
                      <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                        <button
                          type="button"
                          className="primary"
                          style={{ marginRight: 6 }}
                          disabled={busyId === item.id || !canActOnStagedItem(item)}
                          onClick={() => void handleApprove(item)}
                        >
                          Accept
                        </button>
                        <button
                          type="button"
                          className="ghost"
                          disabled={busyId === item.id}
                          onClick={() => void handleReject(item)}
                        >
                          Skip
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <SectionHelp label="How library knowledge improves" testId="knowledge-ops-loop-help">
        <p>
          <strong>Name mappings are the human review queue.</strong> Unrecognized genre and tag
          names wait under Name mappings so you can save an overlay for this installation (built-in
          definitions stay unchanged). A plot or title detail that is simply not fetched yet is
          not an exception: the scheduled tasks retrieve it on their own, paced so large
          libraries do not flood upstream sources. A title shows up under Couldn&apos;t fill in only
          after automatic lookup was tried, retried, and failed; Try again now looks once more,
          and Reject clears it.
        </p>
      </SectionHelp>

      <SummaryStrip summary={summary} loading={!summary && !error} />

      <div id="knowledge-review-workspace" />

      <nav className="knowledge-ops-tabs" aria-label="Library knowledge sections" data-testid="knowledge-ops-tabs">
        {TABS.map((entry) => (
          <button
            key={entry.id}
            type="button"
            className={tab === entry.id ? "is-active" : ""}
            onClick={() => {
              setTab(entry.id);
              setSelected(null);
            }}
            data-testid={`knowledge-ops-tab-${entry.id}`}
          >
            {entry.label}
          </button>
        ))}
      </nav>

      {tab === "taxonomy" ? (
        <>
          <SettingsPanel
            title="Recognized names"
            lead="Built-in genre and tag names, plus the mappings you have saved."
            testId="knowledge-ops-registry-panel"
          >
            <ul className="knowledge-ops-meta-list" data-testid="knowledge-ops-registry-counts">
              <li>Known groups: {registry?.registry?.concept_count ?? "—"}</li>
              <li>Recognized names: {registry?.registry?.alias_count ?? "—"}</li>
              <li>Built-in sets: {registry?.registry?.pack_count ?? "—"}</li>
              <li>Your saved mappings: {registry?.registry?.overlay_alias_count ?? 0}</li>
              <li>
                Saved-name file:{" "}
                {registry?.registry?.overlay_exists
                  ? "ready"
                  : "not created yet"}
              </li>
            </ul>
          </SettingsPanel>
          <SettingsPanel
            title="Names to review"
            lead="Frequently seen genre or tag names that are not recognized yet."
            testId="knowledge-ops-top-facets-panel"
          >
            {topFacets.length === 0 ? (
              <p className="status status-secondary" data-testid="knowledge-ops-top-facets-empty">
                No unrecognized names yet. Saved mappings will keep this list tidy.
              </p>
            ) : (
              <ul className="knowledge-ops-hit-list" data-testid="knowledge-ops-top-facets">
                {topFacets.map((row: any) => (
                  <li key={row.entity_key}>
                    <strong>{row.entity_key}</strong>
                    <span>{row.hit_count} hits</span>
                    {row.payload?.context_source ? (
                      <small>{row.payload.context_source}</small>
                    ) : null}
                  </li>
                ))}
              </ul>
            )}
          </SettingsPanel>
        </>
      ) : null}

      {tab === "demand" ? (
        <SettingsPanel
          title="Requested title details"
          lead="Exceptions only — missing details are fetched automatically."
          testId="knowledge-ops-demand-panel"
        >
          <p className="status status-secondary">
            Rows below were requested for a title but could not be filled automatically. Use{" "}
            <strong>Refresh synopsis</strong> to look again, or Reject to clear the exception
            without changing the title.
          </p>
        </SettingsPanel>
      ) : null}

      {tab === "coverage" ? (
        <SettingsPanel
          title="Missing library knowledge"
          lead="Coverage snapshot, plus titles automatic lookup could not fill in. Gaps that are only waiting their turn are not listed."
          testId="knowledge-ops-coverage-panel"
        >
          {coverageSummary ? (
            <p data-testid="knowledge-ops-coverage-summary">{coverageSummary}</p>
          ) : null}
          {coverageEmbedding ? (
            <p className="status status-secondary" data-testid="knowledge-ops-coverage-embedding">
              {coverageEmbedding}
            </p>
          ) : null}
          <ul className="knowledge-coverage-grid" data-testid="knowledge-ops-coverage-grid">
            {coverageRows.map((row) => (
              <li key={row.id} className="knowledge-coverage-metric" data-testid={`knowledge-ops-coverage-${row.id}`}>
                <span className="knowledge-coverage-metric-value">{row.pctLabel}</span>
                <span className="knowledge-coverage-metric-label">{row.label}</span>
                {row.detail ? (
                  <span className="knowledge-coverage-metric-detail">{row.detail}</span>
                ) : null}
              </li>
            ))}
          </ul>
        </SettingsPanel>
      ) : null}

      {tab === "activity" ? (
        <>
          <SettingsPanel title="Activity trend (30d)" testId="knowledge-ops-trend-panel">
            <Sparkline series={trend} />
          </SettingsPanel>
          <SettingsPanel title="Most common findings" testId="knowledge-ops-top-events-panel">
            {topEvents.length === 0 ? (
              <p className="status status-secondary">No library-knowledge activity recorded yet.</p>
            ) : (
              <ul className="knowledge-ops-hit-list" data-testid="knowledge-ops-top-events">
                {topEvents.map((row) => (
                  <li key={`${row.event_type}:${row.entity_type}:${row.entity_key}`}>
                    <strong>{knowledgeEventDisplayName(row.event_type)}</strong>
                    <span>
                      {row.entity_type}:{row.entity_key} · {row.hit_count} hits
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </SettingsPanel>
        </>
      ) : null}

      {tab !== "activity" ? (
        <>
          <label className="tag-sort-control">
            <span>Status</span>
            <select
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value)}
              data-testid="taxonomy-status-filter"
            >
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
              <option value="resolved">Filled automatically</option>
              <option value="all">All</option>
            </select>
          </label>

          <div className="knowledge-ops-work-layout">
            <SettingsPanel
              title={
                tab === "all"
                  ? "All exceptions"
                  : tab === "taxonomy"
                    ? "Name mappings"
                    : tab === "demand"
                      ? "Requested details"
                      : "Couldn't fill in"
              }
              lead={
                tab === "taxonomy"
                  ? "Primary review: match each unrecognized name to a known group, then Save mapping."
                  : tab === "demand"
                    ? "Requested details that could not be filled — Refresh synopsis or Reject."
                    : tab === "all"
                      ? "Name mappings need review; other rows are titles where automatic lookup gave up."
                      : "Titles where automatic lookup was tried and failed — Try again now or Reject."
              }
              testId="taxonomy-staged-panel"
            >
              {loading ? <p className="status status-secondary">Loading…</p> : null}
              {!loading && items.length === 0 ? (
                <p className="status status-secondary" data-testid="taxonomy-empty">
                  {tab === "taxonomy"
                    ? "No name mappings waiting. Unrecognized genres and tags appear here after they are noticed often enough to merit review."
                    : "Nothing needs attention. Missing plots and details are fetched automatically; a title appears here only if that lookup failed."}
                </p>
              ) : null}
              <ul className="media-issues-list" data-testid="taxonomy-staged-list">
                {items.map((item) => (
                  <StagedRow
                    key={item.id}
                    item={item}
                    busyId={busyId}
                    overrides={overrides}
                    onSelect={setSelected}
                    onApprove={handleApprove}
                    onReject={handleReject}
                    patchOverride={patchOverride}
                    overrideFor={overrideFor}
                    selected={selected?.id === item.id}
                  />
                ))}
              </ul>
            </SettingsPanel>
            <ContextPanel item={selected} onClose={() => setSelected(null)} />
          </div>
        </>
      ) : null}
    </div>
  );
}
