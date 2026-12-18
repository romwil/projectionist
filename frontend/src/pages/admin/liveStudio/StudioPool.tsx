import { useEffect, useMemo, useState } from "react";
import {
  addStudioSource,
  deleteStudioSource,
  patchStudioChannel,
  patchStudioSource,
  type StudioOrder,
  type StudioSource,
  type StudioSourceInput,
  type StudioSourcePatch,
} from "../../../api/liveStudio";
import { useConfirmModal } from "../../../hooks/useConfirmModal";
import useDragReorder from "../../../hooks/useDragReorder";
import {
  ORDER_LABEL,
  SOURCE_ICON,
  inputToMinute,
  minuteToInput,
  SOURCE_KIND_TITLE,
  matchLabel,
  seasonRangeLabel,
  sourceColourVar,
  sourceKindKey,
  sourceRuleChips,
  sourceShares,
  weightName,
  type WeightName,
} from "../../../lib/liveStudio";
import AddSourcePicker from "./AddSourcePicker";
import CuratorRestock from "./CuratorRestock";
import { useStudio } from "./studioContext";

const WEIGHTS: { id: WeightName; label: string }[] = [
  { id: "low", label: "Low" },
  { id: "normal", label: "Normal" },
  { id: "high", label: "High" },
];

const ORDERS: { id: StudioOrder; label: string }[] = [
  { id: "in_order", label: "In order" },
  { id: "rotate", label: "Rotate" },
  { id: "shuffle", label: "Shuffle" },
  { id: "newest_first", label: "Newest" },
];

const YOUTH_CAPS = ["G", "PG", "PG-13"];

function sourceDetail(source: StudioSource): string {
  const rules = source.rules || {};
  switch (sourceKindKey(source)) {
    case "show":
      return seasonRangeLabel(rules.season_from, rules.season_to);
    case "recently_added":
      return `The newest ${rules.limit || 60} movies added`;
    case "curator":
      return "Curator pick · matched to your library's tags";
    case "filter": {
      const f = (rules.filters || {}) as {
        genres?: string[];
        decade?: number;
        content_ratings?: string[];
      };
      const parts = [
        f.genres?.length ? `Genre ${f.genres.join(", ")}` : "",
        f.decade ? `Decade ${f.decade}s` : "",
        f.content_ratings?.length ? `Rated ${f.content_ratings.join(", ")}` : "",
      ].filter(Boolean);
      return parts.join(" · ") || "Every movie";
    }
    case "holiday":
      return "Holiday channel · keeps its own seasonal sync";
    case "items":
      return rules.imported_order ? "Today's lineup, brought over" : "Hand-picked titles";
    default:
      return `${source.match_count} ${source.match_count === 1 ? "title" : "titles"}`;
  }
}

function NumberField({
  value,
  min,
  max,
  label,
  testId,
  onCommit,
}: {
  value: number | undefined;
  min: number;
  max: number;
  label: string;
  testId?: string;
  onCommit: (next: number | undefined) => void;
}) {
  const [text, setText] = useState(value == null ? "" : String(value));
  useEffect(() => setText(value == null ? "" : String(value)), [value]);
  function commit() {
    const trimmed = text.trim();
    if (!trimmed) {
      if (value != null) onCommit(undefined);
      return;
    }
    const n = Math.max(min, Math.min(max, Math.round(Number(trimmed))));
    if (!Number.isFinite(n)) return setText(value == null ? "" : String(value));
    setText(String(n));
    if (n !== value) onCommit(n);
  }
  return (
    <input
      className="lst-inp lst-inp--num"
      type="number"
      inputMode="numeric"
      min={min}
      max={max}
      value={text}
      aria-label={label}
      data-testid={testId}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
      }}
    />
  );
}

/** Studio → Pool (design/boards/live-studio/pool.html): sources, shares and rules. */
export default function StudioPool() {
  const { channel, save } = useStudio();
  const { confirm, modal } = useConfirmModal();
  const [picker, setPicker] = useState(false);
  const [rulesOpen, setRulesOpen] = useState<string | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const sources = channel.sources;
  const rules = channel.rules || {};

  const shares = useMemo(() => sourceShares(sources, channel.blocks), [sources, channel.blocks]);
  const byId = useMemo(() => new Map(sources.map((s) => [s.id, s])), [sources]);
  const colour = useMemo(
    () => new Map(sources.map((s, i) => [s.id, sourceColourVar(i)])),
    [sources],
  );

  const drag = useDragReorder({
    ids: sources.map((s) => s.id),
    onCommit: (next) => void reorder(next),
  });

  useEffect(() => {
    if (!menuFor) return undefined;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (
        event instanceof MouseEvent &&
        (event.target as HTMLElement)?.closest?.("[data-lsp-menu]")
      )
        return;
      setMenuFor(null);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [menuFor]);

  async function reorder(next: string[]) {
    await save(async () => {
      for (const [index, id] of next.entries()) {
        if (byId.get(id)?.position !== index)
          await patchStudioSource(channel.id, id, { position: index });
      }
    });
  }

  function patchSource(source: StudioSource, patch: StudioSourcePatch) {
    return save(() => patchStudioSource(channel.id, source.id, patch));
  }

  async function removeSource(source: StudioSource) {
    setMenuFor(null);
    const ok = await confirm({
      title: `Remove ${source.label || "this source"}?`,
      body: "It leaves the pool and every block that used it. The programme rebuilds after the next 6 hours.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!ok) return;
    await save(() => deleteStudioSource(channel.id, source.id));
  }

  async function addSources(
    items: StudioSourceInput[],
    edits: { id: string; patch: StudioSourcePatch }[] = [],
  ) {
    setPicker(false);
    await save(async () => {
      for (const item of items) await addStudioSource(channel.id, item);
      for (const edit of edits) await patchStudioSource(channel.id, edit.id, edit.patch);
    });
  }

  function setChannelRules(patch: Record<string, unknown>) {
    return save(() => patchStudioChannel(channel.id, { rules: { ...patch } }));
  }

  const youthValue = channel.youth_safe ? String(rules.youth_max_rating || "PG") : "";
  const skipDays = typeof rules.skip_watched_days === "number" ? rules.skip_watched_days : 0;
  const holiday = rules.holiday_takeover as
    | { enabled?: boolean; start_min?: number; end_min?: number }
    | undefined;
  const holidayOn = Boolean(holiday && holiday.enabled !== false);
  const holidayStart = holiday?.start_min ?? 18 * 60;
  const holidayEnd = holiday?.end_min ?? 22 * 60;
  function setHoliday(patch: { enabled?: boolean; start_min?: number; end_min?: number }) {
    const next = { enabled: holidayOn, start_min: holidayStart, end_min: holidayEnd, ...patch };
    if (next.end_min <= next.start_min) return;
    return setChannelRules({ holiday_takeover: next });
  }

  return (
    <div className="lsp" data-testid="lst-pool">
      <div className="lsp-head">
        <div>
          <h2 className="lst-h3">
            <span className="lsp-desk">Pool</span>
            <span className="lsp-phone">
              {sources.length} {sources.length === 1 ? "source" : "sources"}
            </span>
          </h2>
          <p className="lst-mut lsp-desk">
            What this channel can air. Shares set how much airtime each source gets in Mix blocks.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary btn-md lsp-add"
          data-testid="lsp-add"
          onClick={() => setPicker(true)}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            add
          </span>
          Add source
        </button>
      </div>

      {sources.length === 0 ? (
        <div className="lsp-empty" data-testid="lsp-empty">
          <p>Nothing in the pool yet. Add a list, shows, a collection or movies by filter.</p>
          <p className="lst-mut">Until there is, the channel plays filler.</p>
        </div>
      ) : null}

      <div className={`lsp-list${drag.dragging ? " is-dragging" : ""}`} {...drag.containerProps}>
        {drag.order.map((id) => {
          const source = byId.get(id);
          if (!source) return null;
          const kind = sourceKindKey(source);
          const share = shares.get(source.id) || { share: 0, minutes14d: 0 };
          const pct = Math.round(share.share * 100);
          const off = share.share === 0;
          const thin = !off && source.match_minutes < share.minutes14d;
          const tint = colour.get(source.id) || "var(--pj-src-1)";
          const current = weightName(source.weight);
          return (
            <div
              key={source.id}
              {...drag.rowProps(source.id)}
              className={`lsp-src${drag.dragId === source.id ? " is-lifted" : ""}`}
              style={{ ["--lsp-tint" as string]: tint }}
              data-testid={`lsp-src-${source.id}`}
            >
              <div className="lsp-src-row">
                <button
                  type="button"
                  className="lsb-handle lsp-desk"
                  aria-label={`Move ${source.label || "source"} (arrow keys)`}
                  {...drag.handleProps(source.id)}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    drag_indicator
                  </span>
                </button>
                <span className="lsp-icon" aria-hidden="true">
                  <span className="material-symbols-outlined">{SOURCE_ICON[kind] || "list"}</span>
                </span>
                <div className="lsp-src-copy">
                  <div className="lst-eyebrow lsp-desk">{SOURCE_KIND_TITLE[kind] || "Source"}</div>
                  <div className="lsp-src-name">
                    {kind === "curator"
                      ? `“${source.label}”`
                      : source.label || SOURCE_KIND_TITLE[kind]}
                  </div>
                  <div className="lst-mut lsp-desk">{sourceDetail(source)}</div>
                  <div className="lst-mut lst-mono lsp-phone">{matchLabel(source)}</div>
                </div>
                <div className="lsp-count lsp-desk">
                  <div className="lst-mono" data-testid={`lsp-count-${source.id}`}>
                    {matchLabel(source)}
                  </div>
                  {off ? (
                    <span className="kit-pill kit-pill--warn" data-testid={`lsp-off-${source.id}`}>
                      <span className="kit-pill-dot" aria-hidden="true" />
                      Off in blocks
                    </span>
                  ) : thin ? (
                    <span className="kit-pill kit-pill--warn" data-testid={`lsp-thin-${source.id}`}>
                      <span className="kit-pill-dot" aria-hidden="true" />
                      Thin: {source.match_count} {source.match_count === 1 ? "title" : "titles"}
                    </span>
                  ) : null}
                </div>
                <div className="lsp-share">
                  <div
                    className="lsp-seg"
                    role="radiogroup"
                    aria-label={`Share for ${source.label || "source"}`}
                  >
                    {WEIGHTS.map((w) => (
                      <button
                        key={w.id}
                        type="button"
                        role="radio"
                        aria-checked={current === w.id}
                        className={current === w.id ? "is-on" : ""}
                        data-testid={`lsp-weight-${source.id}-${w.id}`}
                        onClick={() =>
                          current !== w.id && void patchSource(source, { weight: w.id })
                        }
                      >
                        {w.label}
                      </button>
                    ))}
                  </div>
                  <div className="lsp-bar lsp-desk">
                    <div className="lsp-bar-track">
                      <div className="lsp-bar-fill" style={{ width: `${pct}%` }} />
                    </div>
                    <span className="lst-mono lst-mut" data-testid={`lsp-share-${source.id}`}>
                      {pct}%
                    </span>
                  </div>
                </div>
                <span className="lst-mono lst-mut lsp-phone lsp-pct">{pct}%</span>
                <div className="lsp-more lsp-desk" data-lsp-menu>
                  <button
                    type="button"
                    className="lsb-ibtn"
                    aria-label={`More for ${source.label || "source"}`}
                    aria-haspopup="menu"
                    aria-expanded={menuFor === source.id}
                    data-testid={`lsp-more-${source.id}`}
                    onClick={() => setMenuFor(menuFor === source.id ? null : source.id)}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      more_horiz
                    </span>
                  </button>
                  {menuFor === source.id ? (
                    <div className="lsb-menu" role="menu">
                      <button
                        type="button"
                        role="menuitem"
                        className="account-menu-item"
                        onClick={() => {
                          setMenuFor(null);
                          setRulesOpen(source.id);
                        }}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          tune
                        </span>
                        Rules
                      </button>
                      <div className="account-menu-sep" role="separator" />
                      <button
                        type="button"
                        role="menuitem"
                        className="account-menu-item"
                        data-tone="danger"
                        data-testid={`lsp-remove-${source.id}`}
                        onClick={() => void removeSource(source)}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          delete
                        </span>
                        Remove from pool
                      </button>
                    </div>
                  ) : null}
                </div>
              </div>
              <div className="lsp-chips lsp-desk">
                {sourceRuleChips(source, rules).map((chip) => (
                  <span className="lsp-chip" key={chip}>
                    {chip}
                  </span>
                ))}
                <button
                  type="button"
                  className="lsp-chip lsp-chip--link"
                  aria-expanded={rulesOpen === source.id}
                  data-testid={`lsp-rules-${source.id}`}
                  onClick={() => setRulesOpen(rulesOpen === source.id ? null : source.id)}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    tune
                  </span>
                  Rules
                </button>
              </div>
              {rulesOpen === source.id ? (
                <SourceRules
                  source={source}
                  onPatch={(patch) => void patchSource(source, patch)}
                  onRemove={() => void removeSource(source)}
                />
              ) : null}
            </div>
          );
        })}
      </div>

      <section className="lsp-rules" aria-labelledby="lsp-rules-h" data-testid="lsp-channel-rules">
        <div className="lsp-rules-h">
          <h3 id="lsp-rules-h" className="lst-h3">
            Channel rules
          </h3>
          <span className="lst-mut">Each source can override these</span>
        </div>
        <div className="lsp-rules-grid">
          <div className="lsp-rule">
            <div className="lst-eyebrow">Order</div>
            <div className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="Order">
              {ORDERS.map((o) => {
                const on = (rules.order || "shuffle") === o.id;
                return (
                  <button
                    key={o.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    className={on ? "is-on" : ""}
                    data-testid={`lsp-order-${o.id}`}
                    onClick={() => !on && void setChannelRules({ order: o.id })}
                  >
                    {o.label}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="lsp-rule">
            <div className="lst-eyebrow">Don&apos;t repeat a title for</div>
            <div className="lsp-rule-field">
              <NumberField
                value={typeof rules.no_repeat_days === "number" ? rules.no_repeat_days : undefined}
                min={0}
                max={60}
                label="Days before a title can repeat"
                testId="lsp-norepeat"
                onCommit={(n) => void setChannelRules({ no_repeat_days: n ?? 0 })}
              />
              <span>days</span>
            </div>
          </div>
          <div className="lsp-rule">
            <div className="lst-eyebrow">Skip what the household watched</div>
            <div className="lsp-rule-field">
              <label className="settings-switch">
                <input
                  type="checkbox"
                  role="switch"
                  checked={skipDays > 0}
                  aria-label="Skip what the household watched"
                  data-testid="lsp-skipwatched"
                  onChange={(e) =>
                    void setChannelRules({ skip_watched_days: e.target.checked ? 30 : 0 })
                  }
                />
                <span className="settings-switch-track" aria-hidden="true" />
              </label>
              {skipDays > 0 ? (
                <>
                  <span>in the last</span>
                  <NumberField
                    value={skipDays}
                    min={1}
                    max={365}
                    label="Days of watching to skip"
                    onCommit={(n) => void setChannelRules({ skip_watched_days: n ?? 0 })}
                  />
                  <span>days</span>
                </>
              ) : (
                <span className="lst-mut">Off</span>
              )}
            </div>
          </div>
          <div className="lsp-rule">
            <div className="lst-eyebrow">Youth cap</div>
            <select
              className="lst-inp lst-select"
              aria-label="Youth cap"
              value={youthValue}
              data-testid="lsp-youth"
              onChange={(e) => {
                const cap = e.target.value;
                void save(() =>
                  patchStudioChannel(
                    channel.id,
                    cap
                      ? { youth_safe: true, rules: { youth_max_rating: cap } }
                      : { youth_safe: false },
                  ),
                );
              }}
            >
              <option value="">None · adults only</option>
              {YOUTH_CAPS.map((cap) => (
                <option key={cap} value={cap}>
                  Youth-safe · up to {cap}
                </option>
              ))}
            </select>
          </div>
          <div className="lsp-rule">
            <div className="lst-eyebrow">Join holidays</div>
            <div className="lsp-rule-field">
              <label className="settings-switch">
                <input
                  type="checkbox"
                  role="switch"
                  checked={holidayOn}
                  aria-label="Join holidays"
                  data-testid="lsp-holiday"
                  onChange={(e) => void setHoliday({ enabled: e.target.checked })}
                />
                <span className="settings-switch-track" aria-hidden="true" />
              </label>
              {holidayOn ? (
                <>
                  <input
                    key={`hs-${holidayStart}`}
                    type="time"
                    step={900}
                    className="lst-inp lst-mono"
                    aria-label="Holiday block starts"
                    data-testid="lsp-holiday-start"
                    defaultValue={minuteToInput(holidayStart)}
                    onBlur={(e) => {
                      const m = inputToMinute(e.target.value);
                      if (m != null && m !== holidayStart) void setHoliday({ start_min: m });
                    }}
                  />
                  <span>to</span>
                  <input
                    key={`he-${holidayEnd}`}
                    type="time"
                    step={900}
                    className="lst-inp lst-mono"
                    aria-label="Holiday block ends"
                    data-testid="lsp-holiday-end"
                    defaultValue={minuteToInput(holidayEnd)}
                    onBlur={(e) => {
                      const raw = inputToMinute(e.target.value);
                      const m = raw === 0 ? 1440 : raw;
                      if (m != null && m !== holidayEnd) void setHoliday({ end_min: m });
                    }}
                  />
                </>
              ) : (
                <span className="lst-mut">Off · the holiday channel still runs</span>
              )}
            </div>
          </div>
        </div>
      </section>

      <CuratorRestock />

      {picker ? (
        <AddSourcePicker
          channel={channel}
          onClose={() => setPicker(false)}
          onAdd={(items, edits) => void addSources(items, edits)}
        />
      ) : null}
      {modal}
    </div>
  );
}

function SourceRules({
  source,
  onPatch,
  onRemove,
}: {
  source: StudioSource;
  onPatch: (patch: StudioSourcePatch) => void;
  onRemove: () => void;
}) {
  const rules = source.rules || {};
  const kind = sourceKindKey(source);
  const order = rules.order;
  return (
    <div className="lsp-src-rules" data-testid={`lsp-src-rules-${source.id}`}>
      <div className="lsp-rule">
        <div className="lst-eyebrow">Order</div>
        <div className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="Source order">
          <button
            type="button"
            role="radio"
            aria-checked={!order}
            className={!order ? "is-on" : ""}
            onClick={() => order && onPatch({ rules: { order: null } })}
          >
            Channel’s
          </button>
          {ORDERS.map((o) => (
            <button
              key={o.id}
              type="button"
              role="radio"
              aria-checked={order === o.id}
              className={order === o.id ? "is-on" : ""}
              data-testid={`lsp-src-order-${source.id}-${o.id}`}
              onClick={() => order !== o.id && onPatch({ rules: { order: o.id } })}
            >
              {ORDER_LABEL[o.id] === "Newest first" ? "Newest" : o.label}
            </button>
          ))}
        </div>
      </div>
      <div className="lsp-rule">
        <div className="lst-eyebrow">Don&apos;t repeat for</div>
        <div className="lsp-rule-field">
          <NumberField
            value={typeof rules.no_repeat_days === "number" ? rules.no_repeat_days : undefined}
            min={0}
            max={60}
            label="Days before a title from this source can repeat"
            testId={`lsp-src-norepeat-${source.id}`}
            onCommit={(n) => onPatch({ rules: { no_repeat_days: n ?? null } })}
          />
          <span>days</span>
          <span className="lst-mut">(empty: the channel’s)</span>
        </div>
      </div>
      {kind === "show" ? (
        <div className="lsp-rule">
          <div className="lst-eyebrow">Seasons</div>
          <div className="lsp-rule-field">
            <NumberField
              value={rules.season_from}
              min={0}
              max={99}
              label="First season"
              testId={`lsp-src-from-${source.id}`}
              onCommit={(n) => onPatch({ rules: { season_from: n ?? null } })}
            />
            <span>to</span>
            <NumberField
              value={rules.season_to}
              min={0}
              max={99}
              label="Last season"
              testId={`lsp-src-to-${source.id}`}
              onCommit={(n) => onPatch({ rules: { season_to: n ?? null } })}
            />
            <label className="lsp-check">
              <input
                type="checkbox"
                checked={Boolean(rules.skip_specials)}
                onChange={(e) => onPatch({ rules: { skip_specials: e.target.checked } })}
              />
              Skip specials
            </label>
          </div>
        </div>
      ) : null}
      {kind === "recently_added" ? (
        <div className="lsp-rule">
          <div className="lst-eyebrow">How many</div>
          <div className="lsp-rule-field">
            <span>The newest</span>
            <NumberField
              value={typeof rules.limit === "number" ? rules.limit : 60}
              min={1}
              max={200}
              label="How many recent movies"
              onCommit={(n) => onPatch({ rules: { limit: n ?? 60 } })}
            />
            <span>movies</span>
          </div>
        </div>
      ) : null}
      <button type="button" className="btn btn-ghost btn-sm lsp-src-remove" onClick={onRemove}>
        Remove from pool
      </button>
    </div>
  );
}
