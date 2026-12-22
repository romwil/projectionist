import { useEffect, useState } from "react";
import {
  getAheadOfTimeCopies,
  removeAheadOfTimeCopy,
  saveAheadOfTimeCopies,
} from "../../api/client";
import SettingsToggle from "./SettingsToggle";

type CopyRow = {
  rating_key?: string;
  title?: string;
  status?: string;
  file_size?: number;
  above_1080p?: boolean;
  watch_count?: number;
};

type BesideRow = {
  rating_key?: string;
  file_name?: string;
  size_bytes?: number;
  last_used_at?: number;
};

type CopiesBody = {
  overnight?: boolean;
  budget_bytes?: number;
  used_bytes?: number;
  queue?: CopyRow[];
  beside?: { used_bytes?: number; copies?: BesideRow[] };
};

const GIB = 1024 * 1024 * 1024;

function formatBytes(bytes: number): string {
  const value = Number(bytes) || 0;
  const gib = value / GIB;
  if (Math.abs(gib) >= 0.1) return `${gib.toFixed(1)} GiB`;
  return `${Math.round(value / (1024 * 1024))} MiB`;
}

/**
 * Owner controls for `.projectionist` copies, kept beside the originals. This panel
 * does not start an encode.
 */
export default function CopiesAhead() {
  const [overnight, setOvernight] = useState(false);
  const [budget, setBudget] = useState("200");
  const [body, setBody] = useState<CopiesBody | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    getAheadOfTimeCopies()
      .then((payload) => {
        if (!live) return;
        const next = payload as CopiesBody;
        setBody(next);
        setOvernight(Boolean(next.overnight));
        const gib = Number(next.budget_bytes || 0) / GIB;
        if (gib > 0) setBudget(String(Math.round(gib)));
      })
      .catch((err: { message?: string }) => {
        if (live) setError(err?.message || "Couldn’t load the copy queue.");
      });
    return () => {
      live = false;
    };
  }, []);

  async function save(nextOvernight = overnight) {
    setBusy(true);
    setError("");
    try {
      const next = (await saveAheadOfTimeCopies(nextOvernight, Number(budget))) as CopiesBody;
      setBody(next);
      setOvernight(Boolean(next.overnight));
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn’t save the copy settings.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(ratingKey: string) {
    setError("");
    try {
      const next = (await removeAheadOfTimeCopy(ratingKey)) as CopiesBody;
      setBody(next);
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn’t remove that copy.");
    }
  }

  const queue = body?.queue || [];
  const beside = body?.beside?.copies || [];
  const used = Number(body?.used_bytes || 0);
  const limit = Number(body?.budget_bytes || 200 * GIB);

  return (
    <div className="playability-report" data-testid="copies-ahead">
      <h4>Copies beside your files</h4>
      <p className="field-help">
        A copy is saved next to its original as a <code>.projectionist</code> file (a normal MP4;
        other media players skip it). It goes when its original changes. When the budget is full,
        the least recently played make room first.
      </p>
      <SettingsToggle
        testId="copies-overnight"
        label="Make copies overnight"
        checked={overnight}
        disabled={busy || !body}
        onChange={(next) => void save(next)}
        help="Makes a 1080p version of titles some screens can’t play as they are. Titles above 1080p first, then the most-watched, one at a time, from 1:00 a.m. to 6:00 a.m."
      />
      <label className="field-help">
        Disk budget (GiB)
        <input
          id="copies-budget"
          data-testid="copies-budget"
          inputMode="decimal"
          value={budget}
          onChange={(event) => setBudget(event.target.value)}
        />
      </label>
      <button type="button" data-testid="copies-save" disabled={busy || !body} onClick={() => void save()}>
        {busy ? "Saving…" : "Save budget"}
      </button>
      {error ? (
        <p className="status status-error" data-testid="copies-error">
          {error}
        </p>
      ) : null}
      <p className="field-help" data-testid="copies-used">
        Used {formatBytes(used)} of {formatBytes(limit)}.
      </p>
      {queue.length ? (
        <ul className="playability-titles" data-testid="copies-queue">
          {queue.map((row) => {
            const key = String(row.rating_key || "");
            const status = String(row.status || "queued");
            return (
              <li key={key} data-testid={`copies-row-${key}`}>
                <strong>{row.title || key}</strong>
                <span className="field-help">
                  {status}
                  {row.above_1080p ? " · above 1080p" : ""}
                  {row.watch_count ? ` · ${row.watch_count} views` : ""}
                  {row.file_size ? ` · ${formatBytes(Number(row.file_size))}` : ""}
                </span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="field-help" data-testid="copies-empty">
          Nothing is queued. Refresh the playability report to rank the library.
        </p>
      )}
      <h4>Saved copies</h4>
      <p className="field-help" data-testid="copies-beside-used">
        {beside.length} {beside.length === 1 ? "copy" : "copies"} · {formatBytes(used)}. With Native
        Play on, the next episode is also made ready while one plays.
      </p>
      {beside.length ? (
        <ul className="playability-titles" data-testid="copies-beside">
          {beside.map((row) => {
            const key = String(row.rating_key || "");
            return (
              <li key={key} data-testid={`copies-beside-row-${key}`}>
                <strong>{row.file_name || key}</strong>
                <span className="field-help">{formatBytes(Number(row.size_bytes || 0))}</span>
                <button
                  type="button"
                  data-testid={`copies-beside-remove-${key}`}
                  onClick={() => void remove(key)}
                >
                  Remove copy
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}
