import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  getAllScheduledTaskHistory,
  getAllScheduledTaskLogs,
  getScheduledTaskHistory,
  getScheduledTaskLog,
  getSubtitleBackfill,
  listScheduledTasks,
  optimizeScheduledTaskRates,
  resetScheduledTaskQuarantine,
  runScheduledTask,
  startSubtitleBackfill,
  stopSubtitleBackfill,
  updateScheduledTask,
} from "../api/client";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import { useBulkActionProgress } from "../components/BulkActionProgress";
import KnowledgeCoverageCard from "../components/KnowledgeCoverageCard";
import {
  CADENCE_PRESETS,
  describeSubtitleBackfill,
  estimateThroughputEta,
  formatDurationMs,
  formatEpoch,
  formatExecutionLogLine,
  formatHistoryRunLine,
  formatInterval,
  formatLastOutcomeLine,
  formatLogLine,
  formatMeasuredRate,
  formatThroughputEstimate,
  formatTaskLastRun,
  formatTaskLastRunDetail,
  formatTaskNextRun,
  isTaskRunning,
  mergeExecutionLogRuns,
  resolveLastOutcome,
  resolveWarmExploreTasks,
  sortScheduledTasks,
  sortTasksByNextRun,
  SUBTITLE_TASK_NAME,
  TASK_SORT_MODES,
  TASK_SORT_STORAGE_KEY,
  summarizeLastStatus,
  taskDisplayName,
  taskRowTone,
} from "../lib/scheduledTasks.js";
import { TASK_VIEWS, resolveTaskView, taskCatchupShortlist } from "../lib/ownerOps.js";
import { useConfirmModal } from "../hooks/useConfirmModal";
import StatusPill, { type StatusTone } from "../components/kit/StatusPill";
import TaskLastRuns from "../components/admin/TaskLastRuns";
import WeeklyRailTaskPanel from "../components/admin/WeeklyRailTaskPanel";

const POLL_IDLE_MS = 5000;
const POLL_ACTIVE_MS = 1200;
const MIN_INTERVAL_SECONDS = 60;
const MAX_INTERVAL_SECONDS = 30 * 86400;

function readStoredSortMode() {
  try {
    const raw = sessionStorage.getItem(TASK_SORT_STORAGE_KEY);
    if (raw === TASK_SORT_MODES.heaviest || raw === TASK_SORT_MODES.next_run) {
      return raw;
    }
  } catch {
    /* private mode */
  }
  return TASK_SORT_MODES.next_run;
}

const TASK_ICONS: Array<[RegExp, string]> = [
  [/sync|scan|index/, "sync"],
  [/live|channel|lineup/, "live_tv"],
  [/subtitle/, "subtitles"],
  [/letter|newsletter|digest|mail|whisper/, "mail"],
  [/backup/, "backup"],
  [/thumb|poster|artwork|image/, "image"],
  [/knowledge|taxonomy|tag|keyword/, "auto_awesome"],
];

/** The task's icon in the table (design/boards/settings-admin/admin-tasks). */
function taskIcon(name: string): string {
  const key = String(name || "").toLowerCase();
  for (const [pattern, icon] of TASK_ICONS) if (pattern.test(key)) return icon;
  return "schedule";
}

/** The status pill: Running, OK, Off, or what went wrong. */
function taskPill(task: any): { tone: StatusTone; label: string } {
  if (isTaskRunning(task)) return { tone: "warn", label: "Running" };
  if (task.quarantine?.is_quarantined) {
    return { tone: "err", label: shortTaskError(task.quarantine?.last_error) || "Paused after errors" };
  }
  if (!task.enabled) return { tone: "mut", label: "Off" };
  const status = String(task.last_status || "").toLowerCase();
  if (status === "failed" || status === "error") {
    return { tone: "err", label: shortTaskError(task.last_error || task.last_run_summary_line) || "Didn't finish" };
  }
  if (!status) return { tone: "mut", label: "Not run yet" };
  return { tone: "ok", label: summarizeLastStatus(task.last_status) };
}

function shortTaskError(raw: unknown): string {
  const line = String(raw || "")
    .split("\n")
    .map((part) => part.trim())
    .find(Boolean);
  if (!line || /traceback/i.test(line)) return "";
  return line.length > 48 ? `${line.slice(0, 47)}…` : line;
}

export default function ScheduledTasksPage() {
  const { start, update, finish } = useBulkActionProgress();
  const { confirm, modal } = useConfirmModal();
  const [items, setItems] = useState<any[]>([]);
  const [idle, setIdle] = useState(false);
  const [running, setRunning] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [selectedName, setSelectedName] = useState<any | null>(null);
  const [events, setEvents] = useState<any[]>([]);
  const [latestSeq, setLatestSeq] = useState(0);
  const [currentRun, setCurrentRun] = useState<any | null>(null);
  const [lastRun, setLastRun] = useState<any | null>(null);
  const [busyNames, setBusyNames] = useState<Set<string>>(() => new Set());
  const [warmStatus, setWarmStatus] = useState("");
  const [warming, setWarming] = useState(false);
  const [optimizingRates, setOptimizingRates] = useState(false);
  const [optimizeStatus, setOptimizeStatus] = useState("");
  const [sortMode, setSortMode] = useState(readStoredSortMode);
  const [optimisticStart, setOptimisticStart] = useState<any | null>(null);
  const [draftInterval, setDraftInterval] = useState<any | null>(null);
  const [customHours, setCustomHours] = useState("");
  const [draftBatch, setDraftBatch] = useState<any | null>(null);
  const [historyRuns, setHistoryRuns] = useState<any[]>([]);
  const [allLogEvents, setAllLogEvents] = useState<any[]>([]);
  const [executionRuns, setExecutionRuns] = useState<any[]>([]);
  const [executionCurrent, setExecutionCurrent] = useState<any | null>(null);
  const [executionLogOpen, setExecutionLogOpen] = useState(false);
  const [nowTick, setNowTick] = useState(() => Date.now() / 1000);
  const [subtitleBackfill, setSubtitleBackfill] = useState<any | null>(null);
  const [subtitleBackfillBusy, setSubtitleBackfillBusy] = useState(false);
  const logEndRef = useRef<any>(null);
  const latestSeqRef = useRef(0);
  const warmExploreNames = useMemo(() => resolveWarmExploreTasks(items), [items]);

  useEffect(() => {
    try {
      sessionStorage.setItem(TASK_SORT_STORAGE_KEY, sortMode);
    } catch {
      /* private mode */
    }
  }, [sortMode]);

  const sortedItems = useMemo(
    () => sortScheduledTasks(items, sortMode, nowTick),
    [items, sortMode, nowTick],
  );

  const [searchParams, setSearchParams] = useSearchParams();
  const taskView = resolveTaskView(searchParams.get("view"));
  const showAllTasks = taskView === TASK_VIEWS.all;
  const visibleItems = useMemo(
    () => (showAllTasks ? sortedItems : taskCatchupShortlist(sortedItems)),
    [showAllTasks, sortedItems],
  );

  function selectTaskView(next: string) {
    const params = new URLSearchParams(searchParams);
    if (next === TASK_VIEWS.all) params.set("view", TASK_VIEWS.all);
    else params.delete("view");
    setSearchParams(params, { replace: true });
  }

  const sortHint = !showAllTasks
    ? "Failed or quarantined tasks first, then Warm Explore, then anything overdue. Disabled and healthy tasks live under All tasks."
    : sortMode === TASK_SORT_MODES.heaviest
      ? "Sorted by duty cycle: last duration ÷ cadence (heaviest first). Disabled tasks sort last."
      : "Ordered by next run (soonest first). Disabled tasks sort last.";

  const selected = useMemo(
    () => items.find((item) => item.name === selectedName) || null,
    [items, selectedName],
  );

  const unifiedExecutionRuns = useMemo(
    () => mergeExecutionLogRuns(executionRuns, executionCurrent),
    [executionRuns, executionCurrent],
  );

  useEffect(() => {
    if (!selected) {
      setDraftInterval(null);
      setCustomHours("");
      setDraftBatch(null);
      return;
    }
    const seconds = Number(selected.run_interval_seconds) || MIN_INTERVAL_SECONDS;
    setDraftInterval(seconds);
    const preset = CADENCE_PRESETS.some((item) => item.seconds === seconds);
    setCustomHours(preset ? "" : String(Math.round((seconds / 3600) * 100) / 100));
    setDraftBatch(
      selected.items_per_cycle != null ? Number(selected.items_per_cycle) : null,
    );
  }, [selectedName, selected?.run_interval_seconds, selected?.items_per_cycle]);

  const liveProgress = useMemo(
    () =>
      estimateThroughputEta(
        selected?.progress,
        draftInterval ?? selected?.run_interval_seconds,
        { savedIntervalSeconds: selected?.run_interval_seconds },
      ),
    [selected?.progress, draftInterval, selected?.run_interval_seconds],
  );

  const cadenceDirty =
    selected != null &&
    draftInterval != null &&
    Number(draftInterval) !== Number(selected.run_interval_seconds);

  const batchDirty =
    selected != null &&
    selected.items_per_cycle != null &&
    draftBatch != null &&
    Number(draftBatch) !== Number(selected.items_per_cycle);

  const selectedOutcome = useMemo(() => {
    if (!selected && !lastRun) {
      return { status: null, reason: "", summaryLine: "", when: null, metrics: {} };
    }
    const merged = {
      ...(selected || {}),
      ...(lastRun
        ? {
            last_status: lastRun.status ?? selected?.last_status,
            last_finished_at: lastRun.finished_at ?? selected?.last_finished_at,
            last_outcome_reason: lastRun.outcome_reason ?? selected?.last_outcome_reason,
            last_run_summary_line: lastRun.summary_line,
            last_run_summary: {
              summary_line: lastRun.summary_line,
              metrics: lastRun.metrics,
              outcome_reason: lastRun.outcome_reason,
              status: lastRun.status,
            },
          }
        : {}),
    };
    return resolveLastOutcome(merged);
  }, [lastRun, selected]);

  const refreshList = useCallback(async () => {
    try {
      const data = await listScheduledTasks();
      const nextItems = data.items || [];
      setItems(nextItems);
      setIdle(Boolean(data.idle));
      setRunning(data.running || null);
      setNowTick(Date.now() / 1000);
      setError("");
      setSelectedName((current: any) => {
        if (current && nextItems.some((item: any) => item.name === current)) {
          return current;
        }
        const ordered = sortTasksByNextRun(nextItems);
        const firstRunning = ordered.find((item) => item.running);
        return firstRunning?.name || ordered[0]?.name || null;
      });
    } catch (err: any) {
      setError((err as { message?: string }).message || "Failed to load scheduled tasks");
    } finally {
      setLoading(false);
    }
  }, []);

  const refreshExecutionLog = useCallback(async () => {
    try {
      const data = await getAllScheduledTaskHistory({ limit: 80 });
      setExecutionRuns(data.runs || []);
      setExecutionCurrent(data.current_run || null);
    } catch (err: any) {
      setActionError((err as { message?: string }).message || "Failed to load execution log");
    }
  }, []);

  const refreshAllTaskLogs = useCallback(async () => {
    try {
      const data = await getAllScheduledTaskLogs({ limit: 200 });
      setAllLogEvents(data.events || []);
    } catch {
      /* last runs stay as they were */
    }
  }, []);

  const refreshLog = useCallback(
    async ({ reset = false } = {}) => {
      if (!selectedName) return;
      try {
        const after = reset ? 0 : latestSeqRef.current;
        const data = await getScheduledTaskLog(selectedName, {
          after_seq: after,
          limit: 300,
        });
        const nextEvents = data.events || [];
        if (reset) {
          setEvents(nextEvents);
        } else if (nextEvents.length) {
          setEvents((prev) => {
            const seen = new Set(prev.map((event) => event.seq));
            const merged = [...prev];
            for (const event of nextEvents) {
              if (!seen.has(event.seq)) merged.push(event);
            }
            return merged.slice(-400);
          });
        }
        if (typeof data.latest_seq === "number") {
          latestSeqRef.current = data.latest_seq;
          setLatestSeq(data.latest_seq);
        }
        setCurrentRun(data.current_run || null);
        setLastRun(data.last_run || null);
        if (data.running !== undefined) {
          setRunning(data.running || null);
        }
      } catch (err: any) {
        setActionError((err as { message?: string }).message || "Failed to load task log");
      }
    },
    [selectedName],
  );

  useEffect(() => {
    refreshList();
    refreshExecutionLog();
    refreshAllTaskLogs();
  }, [refreshList, refreshExecutionLog, refreshAllTaskLogs]);

  useEffect(() => {
    latestSeqRef.current = 0;
    setEvents([]);
    setLatestSeq(0);
    setCurrentRun(null);
    setLastRun(null);
    setOptimisticStart(null);
    setHistoryRuns([]);
    if (selectedName) {
      refreshLog({ reset: true });
      getScheduledTaskHistory(selectedName, { limit: 12 })
        .then((data) => setHistoryRuns(data.runs || []))
        .catch(() => setHistoryRuns([]));
    }
  }, [selectedName, refreshLog]);

  // Drop the optimistic "Started" line once a real start event lands for this task.
  useEffect(() => {
    if (!optimisticStart) return;
    const hasRealStart = events.some(
      (event) =>
        event.task === optimisticStart.task &&
        String(event.message || "").startsWith("Started"),
    );
    const startedAfter =
      currentRun &&
      currentRun.task === optimisticStart.task &&
      Number(currentRun.started_at) >= optimisticStart.ts - 5;
    if (hasRealStart || startedAfter) {
      setOptimisticStart(null);
    }
  }, [events, currentRun, optimisticStart]);

  // Synthetic log lines shown immediately after Run now, or when a running task
  // is selected before its first real event has been polled.
  const displayEvents = useMemo(() => {
    const hasStart = events.some((event) =>
      String(event.message || "").startsWith("Started"),
    );
    if (hasStart) return events;
    const synthetic = [];
    if (optimisticStart && optimisticStart.task === selectedName) {
      synthetic.push({
        seq: -1,
        ts: optimisticStart.ts,
        task: optimisticStart.task,
        level: "status",
        message: "Started (manual)",
        optimistic: true,
      });
    } else if (
      currentRun &&
      currentRun.task === selectedName &&
      !events.length
    ) {
      synthetic.push({
        seq: -1,
        ts: currentRun.started_at,
        task: currentRun.task,
        level: "status",
        message: `Started (${currentRun.trigger || "schedule"})`,
        optimistic: true,
      });
    }
    return [...synthetic, ...events];
  }, [events, optimisticStart, currentRun, selectedName]);

  useEffect(() => {
    const active = Boolean(running) || Boolean(currentRun) || Boolean(executionCurrent);
    const delay = active ? POLL_ACTIVE_MS : POLL_IDLE_MS;
    const tick = () => {
      refreshList();
      refreshLog();
      refreshExecutionLog();
      refreshAllTaskLogs();
    };
    // Each list poll recounts backlogs server-side; a hidden tab should not keep
    // doing that every 1.2–5s. Catch up immediately when the tab returns.
    const timer = setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      tick();
    }, delay);
    const onVisible = () => {
      if (typeof document !== "undefined" && !document.hidden) tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [running, currentRun, executionCurrent, refreshList, refreshLog, refreshExecutionLog, refreshAllTaskLogs]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [displayEvents]);

  async function withBusy(name: any, fn: any) {
    setBusyNames((prev) => new Set(prev).add(name));
    setActionError("");
    try {
      await fn();
      await refreshList();
      await refreshLog({ reset: false });
      await refreshExecutionLog();
      await refreshAllTaskLogs();
      if (name === selectedName) {
        try {
          const data = await getScheduledTaskHistory(name, { limit: 12 });
          setHistoryRuns(data.runs || []);
        } catch {
          /* keep prior history */
        }
      }
    } catch (err: any) {
      setActionError((err as { message?: string }).message || "Action failed");
    } finally {
      setBusyNames((prev) => {
        const next = new Set(prev);
        next.delete(name);
        return next;
      });
    }
  }

  function handleSelect(name: any) {
    setSelectedName(name);
  }

  function handleRun(name: any) {
    setSelectedName(name);
    setOptimisticStart({ task: name, ts: Date.now() / 1000 });
    return withBusy(name, async () => {
      await runScheduledTask(name);
      await refreshLog({ reset: true });
    });
  }

  function handleToggleEnabled(task: any) {
    return withBusy(task.name, async () => {
      await updateScheduledTask(task.name, { enabled: !task.enabled });
    });
  }

  function clampInterval(seconds: any) {
    const value = Math.round(Number(seconds));
    if (!Number.isFinite(value)) return MIN_INTERVAL_SECONDS;
    return Math.min(MAX_INTERVAL_SECONDS, Math.max(MIN_INTERVAL_SECONDS, value));
  }

  function handleCadencePreset(seconds: any) {
    setDraftInterval(clampInterval(seconds));
    setCustomHours("");
  }

  function handleCustomHoursChange(value: any) {
    setCustomHours(value);
    const hours = Number(value);
    if (!Number.isFinite(hours) || hours <= 0) return;
    setDraftInterval(clampInterval(hours * 3600));
  }

  function handleSaveCadence() {
    if (!selected || draftInterval == null) return;
    const next = clampInterval(draftInterval);
    return withBusy(selected.name, async () => {
      await updateScheduledTask(selected.name, { run_interval_seconds: next });
    });
  }

  function handleResetCadence() {
    if (!selected) return;
    const fallback =
      Number(selected.default_run_interval_seconds) ||
      Number(selected.run_interval_seconds) ||
      MIN_INTERVAL_SECONDS;
    setDraftInterval(clampInterval(fallback));
    setCustomHours("");
  }

  function handleSaveBatch() {
    if (!selected || draftBatch == null) return;
    const next = Math.max(1, Math.min(500, Math.round(Number(draftBatch))));
    return withBusy(selected.name, async () => {
      await updateScheduledTask(selected.name, { items_per_cycle: next });
    });
  }

  function handleResetBatch() {
    if (!selected) return;
    const fallback =
      selected.default_items_per_cycle != null
        ? Number(selected.default_items_per_cycle)
        : Number(selected.items_per_cycle);
    if (Number.isFinite(fallback)) setDraftBatch(fallback);
  }

  const subtitleSelected = selectedName === SUBTITLE_TASK_NAME;
  useEffect(() => {
    if (!subtitleSelected) return undefined;
    let cancelled = false;
    getSubtitleBackfill()
      .then((data) => {
        if (!cancelled) setSubtitleBackfill(data);
      })
      .catch(() => {
        /* keep the last status; the list poll surfaces errors */
      });
    return () => {
      cancelled = true;
    };
  }, [subtitleSelected, nowTick]);

  async function handleStartSubtitleBackfill() {
    if (subtitleBackfillBusy) return;
    const confirmed = describeSubtitleBackfill(subtitleBackfill).active || await confirm({
      title: "Backfill subtitles",
      body:
        "Save a household-language subtitle file for every movie and episode?\n\n"
        + "This runs on the server, so you can close this tab. Chat does not pause it. "
        + "Plex text tracks are copied first; OpenSubtitles is asked only when an API key is set. "
        + "Use Stop to end it between titles.",
      confirmLabel: "Backfill subtitles",
    });
    if (!confirmed) return;
    setSubtitleBackfillBusy(true);
    setActionError("");
    try {
      setSubtitleBackfill(await startSubtitleBackfill());
      await refreshList();
    } catch (err: any) {
      setActionError((err as { message?: string }).message || "Couldn’t start the subtitle backfill");
    } finally {
      setSubtitleBackfillBusy(false);
    }
  }

  async function handleStopSubtitleBackfill() {
    if (subtitleBackfillBusy) return;
    setSubtitleBackfillBusy(true);
    setActionError("");
    try {
      setSubtitleBackfill(await stopSubtitleBackfill());
    } catch (err: any) {
      setActionError((err as { message?: string }).message || "Couldn’t stop the subtitle backfill");
    } finally {
      setSubtitleBackfillBusy(false);
    }
  }

  const subtitleBackfillView = describeSubtitleBackfill(subtitleBackfill);

  function handleResetQuarantine(name: any) {
    return withBusy(name, async () => {
      await resetScheduledTaskQuarantine(name);
    });
  }

  async function handleWarmExplore() {
    if (warming || !warmExploreNames.length || running) return;
    setWarming(true);
    setActionError("");
    setWarmStatus("Starting Warm Explore…");
    const started = [];
    const progressId = start({
      label: "Queueing Warm Explore tasks",
      total: warmExploreNames.length,
      asynchronous: true,
    });
    try {
      for (let index = 0; index < warmExploreNames.length; index += 1) {
        const name = warmExploreNames[index];
        await runScheduledTask(name);
        started.push(taskDisplayName(name));
        update(progressId, index + 1);
        setWarmStatus(`Triggered ${started.join(", ")}`);
        // Brief gap so the scheduler can accept the next fire-and-forget run.
        await new Promise((resolve) => setTimeout(resolve, 250));
      }
      const summary = `Warm Explore queued: ${started.join(", ")}`;
      setWarmStatus(summary);
      finish(progressId, { label: summary });
      await refreshList();
    } catch (err: any) {
      const message = (err as { message?: string }).message || "Warm Explore failed";
      setActionError(message);
      setWarmStatus("");
      finish(progressId, { label: message, state: "error" });
    } finally {
      setWarming(false);
    }
  }

  async function handleOptimizeRates() {
    if (optimizingRates) return;
    const confirmed = await confirm({
      title: "Optimize task rates",
      body:
        "Optimize rates for autotune-eligible enrichment tasks?\n\n"
        + "Uses the same safe auto-tune rules as after a successful run: "
        + "nudges batch size and cadence within per-task min/max bounds, "
        + "never disables tasks, and does not start any job. "
        + "Tasks without a recent successful run are skipped.",
      confirmLabel: "Optimize rates",
    });
    if (!confirmed) return;
    setOptimizingRates(true);
    setActionError("");
    setOptimizeStatus("Optimizing rates…");
    try {
      const result = await optimizeScheduledTaskRates();
      const changed = Array.isArray(result.changed) ? result.changed : [];
      const summary =
        result.message
        || (changed.length
          ? `Updated ${changed.length} task${changed.length === 1 ? "" : "s"}`
          : "No cadence changes needed");
      const details = changed
        .slice(0, 6)
        .map((row: any) => {
          const label = taskDisplayName(row.name);
          const parts = [];
          if (row.items_per_cycle_before !== row.items_per_cycle_after) {
            parts.push(
              `batch ${row.items_per_cycle_before}→${row.items_per_cycle_after}`,
            );
          }
          if (row.run_interval_seconds_before !== row.run_interval_seconds_after) {
            parts.push(
              `cadence ${formatInterval(row.run_interval_seconds_before)}→${formatInterval(row.run_interval_seconds_after)}`,
            );
          }
          return parts.length ? `${label}: ${parts.join(", ")}` : label;
        });
      setOptimizeStatus(
        details.length ? `${summary}. ${details.join("; ")}` : summary,
      );
      await refreshList();
    } catch (err: any) {
      setActionError((err as { message?: string }).message || "Optimize rates failed");
      setOptimizeStatus("");
    } finally {
      setOptimizingRates(false);
    }
  }

  return (
    <div className="scheduled-tasks-page" data-testid="scheduled-tasks-page">
      <header className="dash-header settings-page-header">
        <div>
          <h2 className="settings-page-title">Tasks</h2>
          <p className="settings-page-lead">
            What runs in the background, when, and how it went. Failures also land on Needs you in the bell.
          </p>
          <AdminStatusStrip testId="system-tasks-status">
            {`${idle ? "Background work is idle." : "Background work is waiting for a quiet moment."}${
              running ? ` Now running ${taskDisplayName(running)}.` : ""
            }`}
          </AdminStatusStrip>
          <p className="status status-secondary">
            Idle scheduler {idle ? "is idle" : "is waiting for idle"}
            {running ? ` · running ${taskDisplayName(running)}` : ""}
          </p>
          {warmStatus ? (
            <p className="status status-secondary" data-testid="warm-explore-status">
              {warmStatus}
            </p>
          ) : null}
          {optimizeStatus ? (
            <p className="status status-secondary" data-testid="optimize-rates-status">
              {optimizeStatus}
            </p>
          ) : null}
        </div>
        <div className="scheduled-tasks-header-actions">
          <button
            type="button"
            className="primary"
            data-testid="warm-explore-preset"
            disabled={warming || !warmExploreNames.length || Boolean(running)}
            title={
              warmExploreNames.length
                ? `Runs: ${warmExploreNames.map(taskDisplayName).join(", ")}`
                : "No Warm Explore tasks available"
            }
            onClick={handleWarmExplore}
          >
            {warming ? "Warming…" : "Warm Explore"}
          </button>
          <button
            type="button"
            className="ghost"
            data-testid="optimize-rates"
            disabled={optimizingRates}
            title="Safely nudge batch size and cadence for autotune-eligible tasks using the last successful run"
            onClick={handleOptimizeRates}
          >
            {optimizingRates ? "Optimizing…" : "Optimize rates"}
          </button>
          <button type="button" className="ghost" onClick={() => refreshList()} data-testid="tasks-refresh">
            Refresh
          </button>
        </div>
      </header>

      {error ? <p className="dash-panel-error" data-testid="tasks-error">{error}</p> : null}
      {actionError ? (
        <p className="dash-panel-error" data-testid="tasks-action-error">
          {actionError}
        </p>
      ) : null}

      <WeeklyRailTaskPanel />

      <KnowledgeCoverageCard variant="strip" className="scheduled-tasks-coverage" />
      <p
        className="status status-secondary scheduled-tasks-catchup-copy"
        data-testid="scheduled-tasks-catchup-copy"
      >
        Catch-up priority: titles that returned an empty More Like This, Related shelf,
        or recommendation bridge run first in metadata, synopsis, motif, and neighbor
        tasks. Named kinship % is the number to watch — catch-up is the lever, not
        raw similar-cache %. Idle still annotates remaining cosine-only neighbors
        without a full graph rebuild.
      </p>

      {loading ? (
        <p className="status status-secondary">Loading tasks…</p>
      ) : (
        <div className="scheduled-tasks-layout">
          <section className="dash-panel scheduled-tasks-list-panel">
            <div className="scheduled-tasks-list-header">
              <div
                className="scheduled-tasks-sort-control"
                role="group"
                aria-label="Task view"
                data-testid="tasks-view-control"
              >
                <button
                  type="button"
                  className={`ghost scheduled-tasks-sort-option${showAllTasks ? "" : " is-active"}`}
                  data-testid="tasks-view-catchup"
                  aria-pressed={!showAllTasks}
                  onClick={() => selectTaskView(TASK_VIEWS.catchup)}
                >
                  Catch-up
                </button>
                <button
                  type="button"
                  className={`ghost scheduled-tasks-sort-option${showAllTasks ? " is-active" : ""}`}
                  data-testid="tasks-view-all"
                  aria-pressed={showAllTasks}
                  onClick={() => selectTaskView(TASK_VIEWS.all)}
                >
                  All tasks (Advanced)
                </button>
              </div>
              <div
                className="scheduled-tasks-sort-control"
                role="group"
                aria-label="Sort tasks"
                hidden={!showAllTasks}
              >
                <button
                  type="button"
                  className={`ghost scheduled-tasks-sort-option${
                    sortMode === TASK_SORT_MODES.next_run ? " is-active" : ""
                  }`}
                  data-testid="sort-next-run"
                  aria-pressed={sortMode === TASK_SORT_MODES.next_run}
                  onClick={() => setSortMode(TASK_SORT_MODES.next_run)}
                >
                  Next run
                </button>
                <button
                  type="button"
                  className={`ghost scheduled-tasks-sort-option${
                    sortMode === TASK_SORT_MODES.heaviest ? " is-active" : ""
                  }`}
                  data-testid="sort-heaviest"
                  aria-pressed={sortMode === TASK_SORT_MODES.heaviest}
                  onClick={() => setSortMode(TASK_SORT_MODES.heaviest)}
                >
                  Heaviest load
                </button>
              </div>
            </div>
            <p className="scheduled-task-meta scheduled-tasks-sort-hint" data-testid="tasks-sort-hint">
              {sortHint}
            </p>
            <div className="user-management-table-wrap scheduled-tasks-table-wrap">
              <table className="kit-table scheduled-tasks-table" data-testid="scheduled-tasks-table">
                <thead>
                  <tr>
                    <th>Task</th>
                    <th>Last run</th>
                    <th>Status</th>
                    <th>
                      <span className="sr-only">Action</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {!visibleItems.length ? (
                    <tr data-testid="tasks-catchup-empty">
                      <td colSpan={4} className="scheduled-task-meta">
                        Nothing to catch up on. Every task ran cleanly — open All tasks for the full schedule.
                      </td>
                    </tr>
                  ) : null}
                  {visibleItems.map((task) => {
                    const tone = taskRowTone(task);
                    const selectedRow = task.name === selectedName;
                    const busy = busyNames.has(task.name);
                    const nextRunLabel = formatTaskNextRun(task, nowTick);
                    const lastRunLabel = formatTaskLastRun(task);
                    const lastRunDetail = formatTaskLastRunDetail(task);
                    const pill = taskPill(task);
                    const running = isTaskRunning(task);
                    const quarantined = Boolean(task.quarantine?.is_quarantined);
                    return (
                      <Fragment key={task.name}>
                      <tr
                        className={`scheduled-task-row tone-${tone}${selectedRow ? " is-selected" : ""}`}
                        data-testid={`scheduled-task-row-${task.name}`}
                        onClick={() => handleSelect(task.name)}
                      >
                        <td>
                          <div className="scheduled-task-cell">
                            <span className="scheduled-task-icon material-symbols-outlined" aria-hidden="true">
                              {pill.tone === "err" ? "error" : taskIcon(task.name)}
                            </span>
                            <div className="scheduled-task-copy">
                              <div className="scheduled-task-name">{taskDisplayName(task.name)}</div>
                              <div className="scheduled-task-meta" title={`Next: ${nextRunLabel}`}>
                                {formatInterval(task.run_interval_seconds)}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td data-testid={`task-last-run-${task.name}`}>
                          <div className="scheduled-task-cell-truncate" title={lastRunDetail || lastRunLabel}>
                            {running ? "Running" : lastRunLabel}
                          </div>
                        </td>
                        <td>
                          <StatusPill tone={pill.tone}>{pill.label}</StatusPill>
                        </td>
                        <td className="scheduled-task-action" onClick={(event) => event.stopPropagation()}>
                          {running ? null : quarantined || pill.tone === "err" ? (
                            <button
                              type="button"
                              className="ghost"
                              disabled={busy || Boolean(running)}
                              data-testid={`reset-task-${task.name}`}
                              onClick={() =>
                                quarantined ? handleResetQuarantine(task.name) : handleRun(task.name)
                              }
                            >
                              Retry
                            </button>
                          ) : (
                            <button
                              type="button"
                              className="ghost"
                              disabled={busy || Boolean(running) || !task.enabled}
                              data-testid={`run-task-${task.name}`}
                              aria-label={`Run now: ${taskDisplayName(task.name)}`}
                              onClick={() => handleRun(task.name)}
                            >
                              Run now
                            </button>
                          )}
                        </td>
                      </tr>
                      <tr className="scheduled-task-runs-row" data-testid={`scheduled-task-runs-${task.name}`}>
                        <td colSpan={4}>
                          <TaskLastRuns taskName={task.name} events={allLogEvents} />
                        </td>
                      </tr>
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="dash-panel scheduled-tasks-monitor" data-testid="task-monitor-panel">
            <div className="scheduled-tasks-monitor-header">
              <div>
                <h3 className="dash-panel-title">
                  {selected ? taskDisplayName(selected.name) : "Monitor"}
                </h3>
                <p className="status status-secondary">
                  {currentRun
                    ? `Running · started ${formatEpoch(currentRun.started_at)} · ${formatDurationMs(currentRun.elapsed_ms)}`
                    : selectedOutcome.status
                      ? formatLastOutcomeLine(
                          lastRun || {
                            ...selected,
                            last_status: selectedOutcome.status,
                            last_finished_at: selectedOutcome.when,
                            last_outcome_reason: selectedOutcome.reason,
                          },
                        )
                      : "Select a task to monitor output"}
                </p>
                {selected ? (
                  <p className="scheduled-task-meta" data-testid="task-detail-schedule">
                    Next {formatTaskNextRun(selected, nowTick)}
                    {" · "}
                    Last {formatTaskLastRun(selected)}
                  </p>
                ) : null}
                {selected ? (
                  <details className="scheduled-task-meta" data-testid="task-internal-id">
                    <summary>Internal name</summary>
                    {selected.name}
                  </details>
                ) : null}
                {selected?.description ? (
                  <p
                    className="scheduled-task-description"
                    data-testid="task-description"
                  >
                    {selected.description}
                  </p>
                ) : null}
                {!currentRun && selectedOutcome.summaryLine ? (
                  <p className="scheduled-task-meta" data-testid="task-last-summary">
                    {selectedOutcome.summaryLine}
                  </p>
                ) : null}
                {!currentRun && selected ? (
                  <p className="scheduled-task-meta">
                    Run now starts immediately. Skipped means nothing to do or a precondition
                    failed — see the reason in the log below.
                  </p>
                ) : null}
              </div>
              <div className="scheduled-tasks-detail-actions">
                {selected ? (
                  <>
                    <button
                      type="button"
                      className="primary"
                      disabled={
                        busyNames.has(selected.name) ||
                        isTaskRunning(selected) ||
                        Boolean(running)
                      }
                      data-testid="task-detail-run-now"
                      onClick={() => handleRun(selected.name)}
                    >
                      Run now
                    </button>
                    <button
                      type="button"
                      className="ghost"
                      disabled={busyNames.has(selected.name)}
                      data-testid="task-detail-toggle-enabled"
                      onClick={() => handleToggleEnabled(selected)}
                    >
                      {selected.enabled ? "Disable" : "Enable"}
                    </button>
                  </>
                ) : null}
                <button
                  type="button"
                  className="ghost"
                  disabled={!selectedName}
                  data-testid="task-log-refresh"
                  onClick={() => refreshLog({ reset: true })}
                >
                  Refresh log
                </button>
              </div>
            </div>

            {subtitleSelected ? (
              <div className="scheduled-task-cadence" data-testid="subtitle-backfill-panel">
                <div className="scheduled-task-cadence-header">
                  <h4 className="scheduled-task-cadence-title">Backfill subtitles</h4>
                  {subtitleBackfillView.stateLabel ? (
                    <span className="scheduled-task-meta" data-testid="subtitle-backfill-state">
                      {subtitleBackfillView.stateLabel}
                    </span>
                  ) : null}
                </div>
                <p className="scheduled-task-meta" data-testid="subtitle-backfill-progress">
                  {subtitleBackfill ? subtitleBackfillView.progressLine : "Counting titles…"}
                </p>
                {subtitleBackfillView.errorLine ? (
                  <p className="scheduled-task-meta" data-testid="subtitle-backfill-error">
                    {subtitleBackfillView.errorLine}
                  </p>
                ) : null}
                {subtitleBackfillView.keyNote ? (
                  <p className="scheduled-task-meta">{subtitleBackfillView.keyNote}</p>
                ) : null}
                <div className="scheduled-tasks-detail-actions">
                  <button
                    type="button"
                    className="primary"
                    disabled={subtitleBackfillBusy}
                    data-testid="subtitle-backfill-start"
                    onClick={handleStartSubtitleBackfill}
                  >
                    {subtitleBackfillView.active ? "Show running backfill" : "Backfill subtitles"}
                  </button>
                  {subtitleBackfillView.active ? (
                    <button
                      type="button"
                      className="ghost"
                      disabled={subtitleBackfillBusy}
                      data-testid="subtitle-backfill-stop"
                      onClick={handleStopSubtitleBackfill}
                    >
                      Stop
                    </button>
                  ) : null}
                </div>
              </div>
            ) : null}

            {selected ? (
              <div className="scheduled-task-cadence" data-testid="task-cadence-panel">
                <div className="scheduled-task-cadence-header">
                  <h4 className="scheduled-task-cadence-title">Frequency</h4>
                  <span className="scheduled-task-meta">
                    Current {formatInterval(selected.run_interval_seconds)}
                    {cadenceDirty
                      ? ` · draft ${formatInterval(draftInterval)}`
                      : ""}
                  </span>
                </div>
                <div
                  className="scheduled-task-cadence-presets"
                  role="group"
                  aria-label="Cadence presets"
                >
                  {CADENCE_PRESETS.map((preset) => {
                    const active = Number(draftInterval) === preset.seconds;
                    return (
                      <button
                        key={preset.seconds}
                        type="button"
                        className={`ghost scheduled-task-cadence-preset${active ? " is-active" : ""}`}
                        data-testid={`cadence-preset-${preset.label}`}
                        disabled={busyNames.has(selected.name)}
                        onClick={() => handleCadencePreset(preset.seconds)}
                      >
                        {preset.label}
                      </button>
                    );
                  })}
                </div>
                <div className="scheduled-task-cadence-custom">
                  <label htmlFor="task-cadence-hours">
                    Custom hours
                    <input
                      id="task-cadence-hours"
                      type="number"
                      min="0.02"
                      max="720"
                      step="0.25"
                      inputMode="decimal"
                      value={customHours}
                      data-testid="cadence-custom-hours"
                      disabled={busyNames.has(selected.name)}
                      onChange={(event) => handleCustomHoursChange(event.target.value)}
                      placeholder="e.g. 3"
                    />
                  </label>
                  <div className="scheduled-task-cadence-actions">
                    <button
                      type="button"
                      className="ghost"
                      data-testid="cadence-reset"
                      disabled={busyNames.has(selected.name)}
                      onClick={handleResetCadence}
                    >
                      Reset default
                    </button>
                    <button
                      type="button"
                      data-testid="cadence-save"
                      disabled={
                        busyNames.has(selected.name) || !cadenceDirty || draftInterval == null
                      }
                      onClick={handleSaveCadence}
                    >
                      Save frequency
                    </button>
                  </div>
                </div>
                {liveProgress ? (
                  <p
                    className="scheduled-task-throughput"
                    data-testid="task-throughput-estimate"
                  >
                    {formatThroughputEstimate(liveProgress)}
                  </p>
                ) : null}
                {selected.rate && formatMeasuredRate(selected.rate) ? (
                  <p
                    className="scheduled-task-measured-rate"
                    data-testid="task-measured-rate"
                  >
                    {formatMeasuredRate(selected.rate)}
                  </p>
                ) : null}
                {selected.items_per_cycle != null ? (
                  <div className="scheduled-task-batch" data-testid="task-batch-panel">
                    <label htmlFor="task-batch-size">
                      Items per run
                      <input
                        id="task-batch-size"
                        type="number"
                        min="1"
                        max="500"
                        step="1"
                        value={draftBatch ?? ""}
                        data-testid="batch-size-input"
                        disabled={busyNames.has(selected.name)}
                        onChange={(event) => {
                          const value = Number(event.target.value);
                          if (Number.isFinite(value)) setDraftBatch(value);
                          else setDraftBatch(null);
                        }}
                      />
                    </label>
                    <div className="scheduled-task-cadence-actions">
                      <button
                        type="button"
                        className="ghost"
                        data-testid="batch-reset"
                        disabled={busyNames.has(selected.name)}
                        onClick={handleResetBatch}
                      >
                        Reset default
                      </button>
                      <button
                        type="button"
                        data-testid="batch-save"
                        disabled={
                          busyNames.has(selected.name) || !batchDirty || draftBatch == null
                        }
                        onClick={handleSaveBatch}
                      >
                        Save batch
                      </button>
                    </div>
                    {selected.autotune_enabled ? (
                      <p className="scheduled-task-meta">
                        Auto-tune adjusts batch/interval after successful runs within safety
                        caps. Your saved values stick until the next tune or manual edit.
                        Use Optimize rates to recompute a safe cadence/batch from recent runs
                        without starting any job.
                      </p>
                    ) : null}
                    {selected.autotune_enabled ? (
                      <div className="scheduled-task-cadence-actions">
                        <button
                          type="button"
                          className="ghost"
                          data-testid="optimize-rates-detail"
                          disabled={optimizingRates}
                          title="Safely nudge batch size and cadence for autotune-eligible tasks using the last successful run"
                          onClick={handleOptimizeRates}
                        >
                          {optimizingRates ? "Optimizing…" : "Optimize rates"}
                        </button>
                      </div>
                    ) : null}
                  </div>
                ) : null}
                {historyRuns.length ? (
                  <div
                    className="scheduled-task-history"
                    data-testid="task-run-history"
                  >
                    <h4 className="scheduled-task-cadence-title">Recent runs</h4>
                    <ul className="scheduled-task-history-list">
                      {historyRuns.slice(0, 8).map((run) => (
                        <li
                          key={run.id}
                          className="scheduled-task-history-item"
                          data-testid={`task-history-row-${run.id}`}
                        >
                          {formatHistoryRunLine(run)}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}

            <div className="scheduled-tasks-log" data-testid="task-log">
              {displayEvents.length ? (
                displayEvents.map((event) => (
                  <div
                    key={`${event.seq}-${event.ts}`}
                    className={`scheduled-tasks-log-line level-${event.level || "info"}${
                      event.optimistic ? " is-optimistic" : ""
                    }`}
                    data-testid={`task-log-line-${event.seq}`}
                  >
                    {formatLogLine(event)}
                  </div>
                ))
              ) : (
                <p className="dash-empty">
                  No run output yet for this task. Use Run now to start a manual run; skipped
                  lines include a reason when the job exits early.
                </p>
              )}
              <div ref={logEndRef} />
            </div>
            <p className="scheduled-tasks-log-meta">
              {displayEvents.length || latestSeq
                ? `${displayEvents.length} lines${latestSeq ? ` · seq ${latestSeq}` : ""}`
                : optimisticStart || currentRun
                  ? "Starting…"
                  : "Waiting for events"}
              {selectedOutcome.summaryLine && !currentRun
                ? ` · ${selectedOutcome.summaryLine}`
                : ""}
              {selected?.quarantine?.last_error
                ? ` · last error: ${selected.quarantine.last_error}`
                : ""}
            </p>
          </section>
        </div>
      )}

      {!loading ? (
        <section
          className={`dash-panel scheduled-tasks-execution-log${
            executionLogOpen ? " is-open" : ""
          }`}
          data-testid="scheduled-tasks-execution-log"
        >
          <button
            type="button"
            className="scheduled-tasks-execution-log-toggle"
            data-testid="execution-log-toggle"
            aria-expanded={executionLogOpen}
            onClick={() => setExecutionLogOpen((open) => !open)}
          >
            <span className="scheduled-tasks-execution-log-title">
              Execution log
            </span>
            <span className="scheduled-task-meta">
              {unifiedExecutionRuns.length
                ? `${unifiedExecutionRuns.length} recent run${
                    unifiedExecutionRuns.length === 1 ? "" : "s"
                  }`
                : "No runs yet"}
              {" · "}
              {executionLogOpen ? "Collapse" : "Expand"}
            </span>
          </button>
          {executionLogOpen ? (
            <div
              className="scheduled-tasks-execution-log-body"
              data-testid="execution-log-body"
            >
              {unifiedExecutionRuns.length ? (
                <ul className="scheduled-tasks-execution-log-list">
                  {unifiedExecutionRuns.map((run) => (
                    <li
                      key={String(run.id)}
                      className={`scheduled-tasks-execution-log-row status-${
                        String(run.status || "").startsWith("error")
                          ? "error"
                          : run.status || "unknown"
                      }`}
                      data-testid={`execution-log-row-${run.id}`}
                    >
                      <span className="scheduled-tasks-execution-log-line">
                        {formatExecutionLogLine(run)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="dash-empty">
                  No durable run history yet. After a schedule or Run now completes, entries
                  appear here across all tasks.
                </p>
              )}
            </div>
          ) : null}
        </section>
      ) : null}
      {modal}
    </div>
  );
}
