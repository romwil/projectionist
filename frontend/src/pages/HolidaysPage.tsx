import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useConfirmModal } from "../hooks/useConfirmModal";
import { ShelfEditor, type ShelfRail } from "../components/live/SeasonalShelves";
import {
  defaultObservanceId,
  holidaySummary,
  nextOccurrence,
  observanceListState,
  shortDay,
  sortObservances,
} from "../lib/seasonalShelves";
import {
  createHoliday,
  deleteHoliday,
  getHolidayRail,
  listHolidays,
  restoreHolidayDefaults,
  updateHoliday,
} from "../api/client";
import SettingsPageHeader from "../components/settings/SettingsPageHeader";
import SettingsToggle from "../components/settings/SettingsToggle";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";

const EMPTY_FORM = {
  name: "",
  kind: "fixed",
  month: 1,
  day: 1,
  movable_rule: "thanksgiving",
  pre_shoulder_days: 7,
  post_shoulder_days: 2,
  search_terms: "",
  enabled: true,
  schedule_publish: true,
};

function termsToInput(terms: any) {
  return Array.isArray(terms) ? terms.join(", ") : String(terms || "");
}

function inputToTerms(value: any) {
  return String(value || "")
    .split(/[\n,]+/)
    .map((part) => part.trim())
    .filter(Boolean);
}

function observanceToForm(item: any) {
  return {
    name: item.name || "",
    kind: item.kind || "fixed",
    month: item.month ?? 1,
    day: item.day ?? 1,
    movable_rule: item.movable_rule || "thanksgiving",
    pre_shoulder_days: item.pre_shoulder_days ?? 7,
    post_shoulder_days: item.post_shoulder_days ?? 2,
    search_terms: termsToInput(item.search_terms),
    enabled: item.enabled !== false,
    schedule_publish: item.schedule_publish !== false,
  };
}

const TABS = [
  ["shelf", "The shelf"],
  ["dates", "Dates"],
  ["live", "On Live"],
  ["matching", "Matching"],
] as const;

type Tab = (typeof TABS)[number][0];

const STATE_DOT: Record<string, string> = {
  "On Explore now": "now",
  "Coming up": "soon",
  Off: "off",
};

/**
 * Admin → Holidays & seasons, built to design/boards/admin/holidays-desktop
 * (design/specs/admin.md): the Observances list on the left (on Explore now,
 * then soonest, then off; a status dot and the date on every row) and one
 * holiday on the right (its name, the summary line, the On switch, and pill
 * tabs: The shelf · Dates · On Live · Matching). The first upcoming
 * observance opens by default.
 */
export default function HolidaysPage() {
  const [items, setItems] = useState<any[]>([]);
  const [schedule, setSchedule] = useState<any[]>([]);
  const [liveChannels, setLiveChannels] = useState<Record<string, any>>({});
  const [liveChannelsEnabled, setLiveChannelsEnabled] = useState<boolean | null>(null);
  const [selectedId, setSelectedId] = useState<any | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [creating, setCreating] = useState(false);
  const [rail, setRail] = useState<ShelfRail | null>(null);
  const [status, setStatus] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [tab, setTab] = useState<Tab>("shelf");

  const sorted = useMemo(() => sortObservances(items, schedule), [items, schedule]);
  const selected = useMemo(
    () => items.find((item) => item.id === selectedId) || null,
    [items, selectedId],
  );
  const { confirm, modal } = useConfirmModal();

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listHolidays();
      setItems(data.items || []);
      setSchedule(data.schedule || []);
      setLiveChannels(data.live_channels && typeof data.live_channels === "object" ? data.live_channels : {});
      setLiveChannelsEnabled(
        typeof data.live_channels_enabled === "boolean" ? data.live_channels_enabled : null,
      );
      setStatus(null);
    } catch (error: unknown) {
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not load holidays." });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Nothing picked yet: open the first observance on Explore or coming up.
  useEffect(() => {
    if (creating || selectedId != null || !sorted.length) return;
    setSelectedId(defaultObservanceId(sorted, schedule));
  }, [creating, selectedId, sorted, schedule]);

  useEffect(() => {
    if (selected) {
      setCreating(false);
      setForm(observanceToForm(selected));
    }
  }, [selected]);

  const refreshRail = useCallback(async (observanceId: any) => {
    try {
      setRail((await getHolidayRail(observanceId)) as ShelfRail);
    } catch {
      setRail(null);
    }
  }, []);

  // The summary's shelf size when another tab is open (the shelf tab reports its own).
  useEffect(() => {
    if (!selectedId || creating || tab === "shelf") return;
    void refreshRail(selectedId);
  }, [selectedId, creating, tab, refreshRail]);

  function patchForm(patch: any) {
    setForm((prev) => ({ ...prev, ...patch }));
  }

  function pick(id: any) {
    setCreating(false);
    setSelectedId(id);
    setRail(null);
    setStatus(null);
  }

  function startCreate() {
    setCreating(true);
    setSelectedId(null);
    setForm(EMPTY_FORM);
    setRail(null);
    setStatus(null);
  }

  function payloadFromForm() {
    return {
      name: form.name.trim(),
      kind: form.kind,
      month: form.kind === "fixed" ? Number(form.month) : null,
      day: form.kind === "fixed" ? Number(form.day) : null,
      movable_rule: form.kind === "movable" ? form.movable_rule : null,
      pre_shoulder_days: Number(form.pre_shoulder_days) || 0,
      post_shoulder_days: Number(form.post_shoulder_days) || 0,
      search_terms: inputToTerms(form.search_terms),
      enabled: Boolean(form.enabled),
      schedule_publish: Boolean(form.schedule_publish),
    };
  }

  async function handleSave(event: any) {
    event.preventDefault();
    setSaving(true);
    setStatus(null);
    try {
      if (creating || !selectedId) {
        const result = await createHoliday(payloadFromForm());
        const id = result.item?.id;
        await load();
        setCreating(false);
        if (id) setSelectedId(id);
        setTab("shelf");
        setStatus({ type: "success", message: "Holiday added to the household calendar." });
      } else {
        await updateHoliday(selectedId, payloadFromForm());
        await load();
        setStatus({ type: "success", message: "Holiday saved." });
      }
    } catch (error: unknown) {
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not save holiday." });
    } finally {
      setSaving(false);
    }
  }

  async function handleEnabled(next: boolean) {
    if (!selectedId) return;
    patchForm({ enabled: next });
    try {
      await updateHoliday(selectedId, { enabled: next });
      await load();
    } catch (error: unknown) {
      patchForm({ enabled: !next });
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not save holiday." });
    }
  }

  async function handleDelete() {
    if (!selectedId || creating) return;
    if (
      !(await confirm({
        title: "Remove holiday",
        body: `Remove “${selected?.name || "this holiday"}” from the calendar?`,
        confirmLabel: "Remove",
        danger: true,
      }))
    ) {
      return;
    }
    try {
      await deleteHoliday(selectedId);
      setSelectedId(null);
      setRail(null);
      await load();
      setStatus({ type: "success", message: "Holiday removed. Restore defaults can bring built-ins back." });
    } catch (error: unknown) {
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not delete." });
    }
  }

  async function handleRestore() {
    if (
      !(await confirm({
        title: "Restore built-in holidays",
        body: "Restore built-in holidays to their default shoulders and filter terms? Family customs stay.",
        confirmLabel: "Restore defaults",
      }))
    ) {
      return;
    }
    try {
      const data = await restoreHolidayDefaults();
      setItems(data.items || []);
      setStatus({ type: "success", message: "Built-in holidays restored." });
    } catch (error: unknown) {
      setStatus({ type: "error", message: (error as { message?: string }).message || "Could not restore defaults." });
    }
  }

  const shelfCount = Array.isArray(rail?.items) ? rail.items.length : 0;
  const windowRow = schedule.find((row) => row.id === selectedId);
  const activeLiveChannel = !creating && selectedId ? liveChannels[selectedId] || null : null;
  const showForm = creating || (selected && tab !== "shelf");

  const datesFields = (
    <>
      <label className="settings-field">
        <span>Name</span>
        <input
          type="text"
          value={form.name}
          onChange={(e) => patchForm({ name: e.target.value })}
          required
          data-testid="holiday-name"
        />
      </label>
      <label className="settings-field">
        <span>Kind</span>
        <select value={form.kind} onChange={(e) => patchForm({ kind: e.target.value })} data-testid="holiday-kind">
          <option value="fixed">Fixed month/day</option>
          <option value="movable">Movable (US rules)</option>
        </select>
      </label>
      {form.kind === "fixed" ? (
        <div className="settings-field-grid">
          <label className="settings-field">
            <span>Month</span>
            <input
              type="number"
              min={1}
              max={12}
              value={form.month}
              onChange={(e) => patchForm({ month: Number(e.target.value) })}
              data-testid="holiday-month"
            />
          </label>
          <label className="settings-field">
            <span>Day</span>
            <input
              type="number"
              min={1}
              max={31}
              value={form.day}
              onChange={(e) => patchForm({ day: Number(e.target.value) })}
              data-testid="holiday-day"
            />
          </label>
        </div>
      ) : (
        <label className="settings-field">
          <span>Movable rule</span>
          <select
            value={form.movable_rule}
            onChange={(e) => patchForm({ movable_rule: e.target.value })}
            data-testid="holiday-movable-rule"
          >
            <option value="thanksgiving">Thanksgiving (4th Thursday in November)</option>
            <option value="labor_day">Labor Day (1st Monday in September)</option>
            <option value="arbor_day">Arbor Day (last Friday in April)</option>
          </select>
        </label>
      )}
      <div className="settings-field-grid">
        <label className="settings-field">
          <span>Days before</span>
          <input
            type="number"
            min={0}
            max={90}
            value={form.pre_shoulder_days}
            onChange={(e) => patchForm({ pre_shoulder_days: Number(e.target.value) })}
            data-testid="holiday-pre-shoulder"
          />
        </label>
        <label className="settings-field">
          <span>Days after</span>
          <input
            type="number"
            min={0}
            max={90}
            value={form.post_shoulder_days}
            onChange={(e) => patchForm({ post_shoulder_days: Number(e.target.value) })}
            data-testid="holiday-post-shoulder"
          />
        </label>
      </div>
      {!creating && selected ? (
        <p className="hol-hint" data-testid="holiday-grounding">
          {windowRow?.window_start
            ? `On Explore ${shortDay(windowRow.window_start)} – ${shortDay(windowRow.window_end)}, around ${shortDay(windowRow.grounding_date)}.`
            : `Next: ${shortDay(nextOccurrence(selected)) || selected.grounding_date_label || "follows the calendar"}.`}
        </p>
      ) : null}
    </>
  );

  const liveFields = (
    <>
      <SettingsToggle
        id="holiday-schedule"
        checked={Boolean(form.schedule_publish)}
        onChange={(v) => patchForm({ schedule_publish: v })}
        label="Live carries a block for this holiday"
        help="When on, Projectionist creates a curated Live channel for this holiday while its window is active."
        testId="holiday-schedule-toggle"
      />
      {activeLiveChannel ? (
        <p className="hol-hint" data-testid="holiday-live-channel-status">
          Live channel active:{" "}
          <strong>
            {activeLiveChannel.number ? `Ch. ${activeLiveChannel.number} · ` : ""}
            {activeLiveChannel.name}
          </strong>
          {activeLiveChannel.title_count
            ? ` (${activeLiveChannel.title_count} ${activeLiveChannel.title_count === 1 ? "title" : "titles"})`
            : ""}
          {" · "}
          <Link to="/live" data-testid="holiday-live-guide-link">
            Open Live Guide
          </Link>
          .
        </p>
      ) : liveChannelsEnabled === false && form.schedule_publish ? (
        <p className="hol-hint" data-testid="holiday-live-channel-status">
          Live Channels is currently off — turn it on in{" "}
          <Link to="/admin/live/channels">Live settings</Link> to air this holiday channel.
        </p>
      ) : null}
      <p className="hol-hint">
        Channel settings stay on{" "}
        <Link to="/admin/live/channels" data-testid="holiday-live-link">
          Live
        </Link>
        .
      </p>
    </>
  );

  const matchingFields = (
    <label className="settings-field">
      <span>Keyword terms</span>
      <textarea
        rows={3}
        value={form.search_terms}
        onChange={(e) => patchForm({ search_terms: e.target.value })}
        placeholder="christmas, santa claus, nutcracker"
        data-testid="holiday-search-terms"
      />
      <span className="settings-field-hint">
        Specific words count on their own. Broad words such as winter or family only count when a
        keyword or the plot already matches the holiday.
      </span>
    </label>
  );

  return (
    <div className="hol-page" data-testid="admin-holidays">
      <SettingsPageHeader title="Holidays & seasons">
        One place for every holiday: when it shows up, what&rsquo;s on its Explore shelf, and what
        Live plays.
      </SettingsPageHeader>
      <AdminStatusStrip testId="live-holidays-status">
        {loading
          ? "Loading the household calendar."
          : `${items.length} ${items.length === 1 ? "holiday" : "holidays"} on the calendar.`}
      </AdminStatusStrip>

      {status ? (
        <p
          className={`status ${status.type === "error" ? "status-error" : "status-success"}`}
          data-testid="holidays-status"
        >
          {status.message}
        </p>
      ) : null}

      <div className="hol-panes">
        <aside className="hol-list" data-testid="holidays-list-panel" aria-label="Observances">
          <div className="hol-list-head">
            <h3>Observances</h3>
            <button type="button" className="hol-link" onClick={startCreate} data-testid="holidays-add">
              + Add your own
            </button>
          </div>
          {loading && !items.length ? <p className="hol-hint">Loading the household calendar…</p> : null}
          <ul className="hol-list-rows" data-testid="holidays-list">
            {sorted.map((item) => {
              const active = !creating && item.id === selectedId;
              const state = observanceListState(item, schedule);
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`hol-list-row${active ? " is-active" : ""}`}
                    aria-current={active ? "true" : undefined}
                    data-testid={`holiday-row-${item.id}`}
                    onClick={() => pick(item.id)}
                  >
                    <span className="hol-list-name">
                      {item.name}
                      <span className="hol-list-date">{shortDay(nextOccurrence(item))}</span>
                    </span>
                    <span className="hol-list-state">
                      <i className={`hol-dot hol-dot--${STATE_DOT[state] || "off"}`} aria-hidden="true" />
                      {state}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <button
            type="button"
            className="hol-list-restore"
            onClick={handleRestore}
            data-testid="holidays-restore-defaults"
          >
            Restore the built-in holidays
          </button>
        </aside>

        <section className="hol-detail" data-testid="holidays-editor-panel">
          {creating ? (
            <div className="hol-detail-head">
              <span className="hol-detail-title">
                <h2>New holiday</h2>
                <span className="hol-detail-summary">
                  Name it, pin its date, and say which words match. The shelf comes after.
                </span>
              </span>
            </div>
          ) : selected ? (
            <>
              <div className="hol-detail-head">
                <span className="hol-detail-title">
                  <h2>{selected.name}</h2>
                  <span className="hol-detail-summary" data-testid="holiday-summary">
                    {holidaySummary({ item: selected, schedule, shelfCount })}
                  </span>
                </span>
                <label className="hol-switch" data-testid="holiday-enabled-toggle">
                  <span>{form.enabled ? "On" : "Off"}</span>
                  <span className="kit-switch">
                    <input
                      id="holiday-enabled"
                      type="checkbox"
                      role="switch"
                      checked={Boolean(form.enabled)}
                      aria-label={`Show ${selected.name} on Explore`}
                      onChange={(event) => void handleEnabled(event.target.checked)}
                    />
                    <span className="kit-switch-track" aria-hidden="true" />
                  </span>
                </label>
              </div>
              <div className="hol-tabs" role="tablist" aria-label="Holiday sections">
                {TABS.map(([id, label]) => (
                  <button
                    key={id}
                    type="button"
                    role="tab"
                    aria-selected={tab === id}
                    className={`hol-tab${tab === id ? " is-active" : ""}`}
                    data-testid={`holiday-tab-${id}`}
                    onClick={() => setTab(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </>
          ) : loading ? null : (
            <p className="hol-hint">Pick an observance on the left, or add a family day.</p>
          )}

          {selected && !creating && tab === "shelf" ? (
            <div data-testid="holidays-rail-panel">
              <ShelfEditor key={selected.id} item={selected} onRail={setRail} onSaved={() => void load()} />
            </div>
          ) : null}

          {showForm ? (
            <form onSubmit={handleSave} className="hol-form">
              {creating || tab === "dates" ? datesFields : null}
              {creating || tab === "matching" ? matchingFields : null}
              {creating || tab === "live" ? liveFields : null}
              <div className="settings-actions">
                <button type="submit" className="primary" disabled={saving} data-testid="holiday-save">
                  {saving ? "Saving…" : creating ? "Create holiday" : "Save changes"}
                </button>
                {creating ? (
                  <button type="button" className="ghost" onClick={() => pick(null)}>
                    Cancel
                  </button>
                ) : (
                  <button type="button" className="ghost" onClick={handleDelete} data-testid="holiday-delete">
                    Delete
                  </button>
                )}
              </div>
            </form>
          ) : null}
        </section>
      </div>
      {modal}
    </div>
  );
}
