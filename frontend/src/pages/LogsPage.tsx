import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getAdminLogs } from "../api/client";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import StatusPill from "../components/kit/StatusPill";

const LEVELS = [
  { value: "", label: "All levels" },
  { value: "DEBUG", label: "DEBUG+" },
  { value: "INFO", label: "INFO+" },
  { value: "WARNING", label: "WARNING+" },
  { value: "ERROR", label: "ERROR+" },
];

const QUICK_TABS = [
  { value: "", label: "All" },
  { value: "WARNING", label: "Warnings" },
  { value: "ERROR", label: "Errors" },
];

const MAX_VISIBLE = 800;
const NEAR_BOTTOM_PX = 80;

function levelClass(level: any) {
  const normalized = String(level || "").toUpperCase();
  if (normalized === "ERROR" || normalized === "CRITICAL") return "klc-lg2-lvl-error";
  if (normalized === "WARNING" || normalized === "WARN") return "klc-lg2-lvl-warn";
  if (normalized === "DEBUG") return "klc-lg2-lvl-debug";
  return "klc-lg2-lvl-info";
}

type buildStreamUrlProps = {
  afterOffset?: any;
  level?: any;
  loggerName?: any;
  q?: any;
};

function buildStreamUrl({ afterOffset, level, loggerName, q }: buildStreamUrlProps) {
  const params = new URLSearchParams();
  if (afterOffset != null) params.set("after_offset", String(afterOffset));
  if (level) params.set("level", level);
  if (loggerName) params.set("logger", loggerName);
  if (q) params.set("q", q);
  const qs = params.toString();
  return `/api/admin/logs/stream${qs ? `?${qs}` : ""}`;
}

export default function LogsPage() {
  const [lines, setLines] = useState<any[]>([]);
  const [loggers, setLoggers] = useState<any[]>([]);
  const [path, setPath] = useState("");
  const [warning, setWarning] = useState("");
  const [level, setLevel] = useState("INFO");
  const [loggerName, setLoggerName] = useState("");
  const [loggerDraft, setLoggerDraft] = useState("");
  const [q, setQ] = useState("");
  const [qDraft, setQDraft] = useState("");
  const [follow, setFollow] = useState(true);
  const [streaming, setStreaming] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [nextOffset, setNextOffset] = useState(0);

  const scrollerRef = useRef<any>(null);
  const followRef = useRef(true);
  const nextOffsetRef = useRef(0);
  const seenIdsRef = useRef(new Set());

  useEffect(() => {
    followRef.current = follow;
  }, [follow]);

  const mergeLines = useCallback((incoming: any) => {
    if (!incoming?.length) return;
    setLines((prev) => {
      const seen = seenIdsRef.current;
      const merged = [...prev];
      for (const line of incoming) {
        const id = line.id ?? `${line.timestamp}|${line.raw}`;
        if (seen.has(id)) continue;
        seen.add(id);
        merged.push(line);
      }
      if (merged.length > MAX_VISIBLE) {
        const dropped = merged.splice(0, merged.length - MAX_VISIBLE);
        for (const row of dropped) {
          seen.delete(row.id ?? `${row.timestamp}|${row.raw}`);
        }
      }
      return merged;
    });
  }, []);

  const scrollToBottom = useCallback(() => {
    const el = scrollerRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, []);

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await getAdminLogs({
        limit: 400,
        level: level || undefined,
        logger: loggerName.trim() || undefined,
        q: q || undefined,
      });
      seenIdsRef.current = new Set();
      const items = data.lines || [];
      for (const line of items) {
        seenIdsRef.current.add(line.id ?? `${line.timestamp}|${line.raw}`);
      }
      setLines(items);
      setLoggers(data.loggers || []);
      setPath(data.path || "");
      setWarning(data.sensitive_warning || "");
      const offset = typeof data.next_offset === "number" ? data.next_offset : 0;
      setNextOffset(offset);
      nextOffsetRef.current = offset;
      if (!data.exists) {
        setError("Log file not created yet — it appears after the app writes its first line.");
      }
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not load logs.");
      setLines([]);
    } finally {
      setLoading(false);
    }
  }, [level, loggerName, q]);

  useEffect(() => {
    loadSnapshot();
  }, [loadSnapshot]);

  useEffect(() => {
    if (loading) return undefined;
    const url = buildStreamUrl({
      afterOffset: nextOffsetRef.current,
      level,
      loggerName: loggerName.trim(),
      q,
    });
    let closed = false;
    let source: EventSource;
    try {
      source = new EventSource(url, { withCredentials: true });
    } catch (err: any) {
      setError((err as { message?: string }).message || "Could not open log stream.");
      return undefined;
    }
    setStreaming(true);

    source.addEventListener("ready", (event) => {
      try {
        const payload = JSON.parse(event.data || "{}");
        if (payload.path) setPath(payload.path);
        if (payload.sensitive_warning) setWarning(payload.sensitive_warning);
        if (typeof payload.next_offset === "number") {
          nextOffsetRef.current = payload.next_offset;
          setNextOffset(payload.next_offset);
        }
      } catch {
        /* ignore malformed ready */
      }
    });

    source.addEventListener("log", (event) => {
      try {
        const line = JSON.parse(event.data || "{}");
        mergeLines([line]);
        if (typeof line.id === "number") {
          const end = line.id + ((line.raw || "").length + 1);
          if (end > nextOffsetRef.current) {
            nextOffsetRef.current = end;
            setNextOffset(end);
          }
        }
      } catch {
        /* ignore malformed line */
      }
    });

    source.addEventListener("error", (event) => {
      if ((event as any)?.data) {
        try {
          const payload = JSON.parse((event as any).data);
          if (payload.error) setError(payload.error);
        } catch {
          /* browser connection error — EventSource will retry */
        }
      }
    });

    source.onerror = () => {
      if (closed) return;
      setStreaming(false);
    };
    source.onopen = () => {
      if (!closed) setStreaming(true);
    };

    return () => {
      closed = true;
      setStreaming(false);
      source.close();
    };
  }, [loading, level, loggerName, q, mergeLines]);

  useEffect(() => {
    if (!follow) return;
    scrollToBottom();
  }, [lines, follow, scrollToBottom]);

  function handleScroll() {
    const el = scrollerRef.current;
    if (!el) return;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distance <= NEAR_BOTTOM_PX;
    if (!nearBottom && followRef.current) {
      setFollow(false);
    } else if (nearBottom && !followRef.current) {
      setFollow(true);
    }
  }

  function applySearch(event: React.FormEvent) {
    event.preventDefault();
    setQ(qDraft.trim());
  }

  function handleDownload() {
    const text = lines
      .map((line) => line.raw || `${line.timestamp || ""} ${line.level || "INFO"} ${line.logger || ""} ${line.message || ""}`)
      .join("\n");
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "projectionist-logs.txt";
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const loggerOptions = useMemo(() => {
    const set = new Set(loggers);
    if (loggerName) set.add(loggerName);
    return Array.from(set);
  }, [loggers, loggerName]);

  const activeQuickTab = level === "WARNING" ? "WARNING" : level === "ERROR" ? "ERROR" : "";

  return (
    <div className="logs-page" data-testid="logs-page">
      <header className="klc-head" data-testid="logs-header">
        <div>
          <h1 className="settings-page-title">Logs</h1>
          <p className="klc-sub">What the server has been doing. Newest first.</p>
          <AdminStatusStrip testId="system-logs-status">
            Recent lines with secrets stripped. Warnings and errors are the ones to read first.
          </AdminStatusStrip>
        </div>
        <div className="klc-head-actions">
          <button
            type="button"
            className="ghost"
            data-testid="logs-download"
            onClick={handleDownload}
            disabled={lines.length === 0}
          >
            Download
          </button>
          <button
            type="button"
            className="ghost"
            data-testid="logs-refresh"
            onClick={() => loadSnapshot()}
          >
            Refresh
          </button>
          <button
            type="button"
            className={follow ? "primary" : "ghost"}
            data-testid="logs-follow-toggle"
            aria-pressed={follow}
            onClick={() => {
              const next = !follow;
              setFollow(next);
              if (next) scrollToBottom();
            }}
          >
            {follow ? "Following" : "Follow"}
          </button>
        </div>
      </header>

      {warning ? (
        <p className="logs-sensitive-warning" data-testid="logs-sensitive-warning" role="note">
          {warning}
        </p>
      ) : null}

      <section className="klc-card" aria-label="Log lines" data-testid="logs-card">
        <div className="klc-fb" data-testid="logs-toolbar">
          <div className="klc-ptabs" role="group" aria-label="Log severity filter">
            {QUICK_TABS.map((tab) => (
              <button
                key={tab.label}
                type="button"
                className={activeQuickTab === tab.value ? "is-on" : ""}
                data-testid={`logs-quick-level-${tab.label.toLowerCase()}`}
                onClick={() => setLevel(tab.value)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <select
            className="klc-sel"
            aria-label="Log level"
            value={level}
            onChange={(event) => setLevel(event.target.value)}
            data-testid="logs-level-filter"
          >
            {LEVELS.map((option) => (
              <option key={option.value || "all"} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>

          <form
            style={{ display: "inline-flex", gap: 6, alignItems: "center" }}
            onSubmit={(event) => {
              event.preventDefault();
              setLoggerName(loggerDraft.trim());
            }}
          >
            <input
              className="klc-inp"
              list="logs-logger-options"
              value={loggerDraft}
              onChange={(event) => setLoggerDraft(event.target.value)}
              onBlur={() => setLoggerName(loggerDraft.trim())}
              placeholder="Every area"
              aria-label="Filter by logger area"
              data-testid="logs-logger-filter"
            />
            <datalist id="logs-logger-options">
              {loggerOptions.map((name) => (
                <option key={name} value={name} />
              ))}
            </datalist>
            <button type="submit" className="ghost" data-testid="logs-logger-apply">
              Apply
            </button>
          </form>

          <form
            style={{ display: "inline-flex", gap: 6, alignItems: "center" }}
            onSubmit={applySearch}
          >
            <input
              className="klc-inp"
              value={qDraft}
              onChange={(event) => setQDraft(event.target.value)}
              placeholder="Search the logs"
              aria-label="Search log text"
              data-testid="logs-q-filter"
            />
            <button type="submit" className="ghost" data-testid="logs-q-apply">
              Apply
            </button>
          </form>

          <span className="klc-fb-meta" data-testid="logs-meta">
            <StatusPill tone={streaming ? "ok" : "mut"}>{streaming ? "Live" : "Idle"}</StatusPill>
            <span>secrets are always hidden</span>
            {path ? <code title={path}>{path.split("/").pop()}</code> : null}
            {nextOffset ? <span>· offset {nextOffset}</span> : null}
          </span>
        </div>

        {error ? (
          <p className="dash-panel-error" style={{ padding: "12px 20px" }} data-testid="logs-error">
            {error}
          </p>
        ) : null}

        {loading && !lines.length ? (
          <p className="status status-secondary" style={{ padding: "16px 20px" }}>
            Loading logs…
          </p>
        ) : (
          <div
            className="logs-scroller"
            ref={scrollerRef}
            onScroll={handleScroll}
            data-testid="logs-scroller"
          >
            {lines.length === 0 ? (
              <p className="dash-empty" style={{ padding: "20px" }} data-testid="logs-empty">
                No lines match the current filters.
              </p>
            ) : (
              <ol className="klc-lg2">
                {lines.map((line) => (
                  <li
                    key={line.id ?? `${line.timestamp}|${line.raw}`}
                    className="klc-lg2-row"
                    data-testid="logs-line"
                    data-level={line.level}
                  >
                    <span className="klc-lg2-time">{line.timestamp || "—"}</span>
                    <span className={levelClass(line.level)}>{line.level || "INFO"}</span>
                    <span className="klc-lg2-logger" title={line.logger}>
                      {line.logger || "—"}
                    </span>
                    <span className="klc-lg2-msg">{line.message || line.raw}</span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
