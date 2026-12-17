import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import {
  addStudioBlock,
  deleteStudioBlock,
  patchStudioBlock,
  type StudioBlock,
  type StudioBlockInput,
  type StudioPattern,
  type StudioSource,
} from "../../../api/liveStudio";
import { useConfirmModal } from "../../../hooks/useConfirmModal";
import useMediaQuery from "../../../hooks/useMediaQuery";
import {
  DAY_LETTER,
  DAY_LONG,
  DAY_SHORT,
  PATTERN_HELP,
  PATTERN_LABEL,
  blockName,
  blockSegments,
  blockSourcesLabel,
  daysLabel,
  inputToMinute,
  minuteRangeLabel,
  minuteToInput,
  snapMinutes,
  sourceColourVar,
  toggleDay,
  weekdayIndex,
} from "../../../lib/liveStudio";
import { useStudio } from "./studioContext";

/** Studio · Schedule (design/boards/live-studio/schedule.html). */

const PATTERNS: StudioPattern[] = ["mix", "marathon", "pairs", "feature"];
const LABEL_COL = 52;
const ROW_H = 46;
const HOUR_LABELS = [0, 3, 6, 9, 12, 15, 18, 21, 24];
const PHONE_HOUR = 22;

type Editing = { id: string | null; block: StudioBlockInput };

function hourLabel(hour: number): string {
  if (hour === 24) return "12a";
  const h = hour % 12 || 12;
  return `${h}${hour < 12 ? "a" : "p"}`;
}

function toInput(block: StudioBlock): StudioBlockInput {
  return {
    days: block.days,
    start_min: block.start_min,
    end_min: block.end_min,
    pattern: block.pattern,
    source_ids: [...block.source_ids],
    label: block.label || "",
    feature_source_id: block.feature_source_id || "",
  };
}

function nowMinute(): number {
  const d = new Date();
  return d.getHours() * 60 + d.getMinutes();
}

/** A block's fill: one source's colour, or stripes of the sources (the whole pool when none). */
function blockFill(
  block: Pick<StudioBlockInput, "pattern" | "source_ids" | "feature_source_id">,
  sources: StudioSource[],
): CSSProperties {
  const index = (id: string) => sources.findIndex((s) => s.id === id);
  const single =
    block.pattern === "feature" && block.feature_source_id
      ? block.feature_source_id
      : block.source_ids.length === 1
        ? block.source_ids[0]
        : "";
  if (single && index(single) >= 0) {
    return {
      background: `color-mix(in srgb, ${sourceColourVar(index(single))} 55%, var(--pj-s2))`,
    };
  }
  const ids = block.source_ids.length ? block.source_ids : sources.slice(0, 3).map((s) => s.id);
  const colours = ids
    .map(index)
    .filter((i) => i >= 0)
    .slice(0, 3)
    .map((i) => `color-mix(in srgb, ${sourceColourVar(i)} 30%, var(--pj-s2))`);
  if (!colours.length) return { background: "var(--pj-s3)" };
  const stops = colours.map((c, i) => `${c} ${i * 12}px ${(i + 1) * 12}px`).join(", ");
  return { background: `repeating-linear-gradient(90deg, ${stops})` };
}

export default function StudioSchedule() {
  const { channel, save, setDraft } = useStudio();
  const { confirm, modal } = useConfirmModal();
  const phone = useMediaQuery("(max-width: 760px)");
  const sources = channel.sources;
  const blocks = channel.blocks;
  const [editing, setEditing] = useState<Editing | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [phoneDay, setPhoneDay] = useState(() => weekdayIndex(new Date()));
  const [now, setNow] = useState(() => ({ day: weekdayIndex(new Date()), minute: nowMinute() }));

  useEffect(() => {
    const timer = window.setInterval(
      () => setNow({ day: weekdayIndex(new Date()), minute: nowMinute() }),
      60_000,
    );
    return () => window.clearInterval(timer);
  }, []);

  // The preview shows the block being edited (marked Draft) before it is saved.
  useEffect(() => {
    if (!editing) {
      setDraft(null);
      return;
    }
    const list: StudioBlockInput[] = blocks
      .filter((b) => b.id !== editing.id)
      .map((b) => ({ ...toInput(b), position: b.position }));
    const position = editing.id
      ? (blocks.find((b) => b.id === editing.id)?.position ?? list.length)
      : list.length;
    list.push({ ...editing.block, position });
    setDraft({ blocks: list });
  }, [editing, blocks, setDraft]);

  useEffect(() => () => setDraft(null), [setDraft]);

  useEffect(() => {
    if (!menuFor) return undefined;
    const close = (event: Event) => {
      if (
        event instanceof MouseEvent &&
        (event.target as HTMLElement)?.closest?.("[data-lss-menu]")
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

  function startNew(day: number, start = 20 * 60, end = 22 * 60) {
    setEditing({
      id: null,
      block: {
        days: toggleDay("0000000", day),
        start_min: start,
        end_min: end,
        pattern: "mix",
        source_ids: [],
        label: "",
        feature_source_id: "",
      },
    });
  }

  function edit(block: StudioBlock) {
    setMenuFor(null);
    setEditing({ id: block.id, block: toInput(block) });
  }

  async function commit(next: Editing) {
    const ok = await save<unknown>(() =>
      next.id
        ? patchStudioBlock(channel.id, next.id, next.block)
        : addStudioBlock(channel.id, next.block),
    );
    if (ok !== undefined) setEditing(null);
  }

  async function duplicate(block: StudioBlockInput, days: string) {
    await save(() => addStudioBlock(channel.id, { ...block, days }));
  }

  async function remove(id: string, name: string) {
    setMenuFor(null);
    const ok = await confirm({
      title: `Delete ${name}?`,
      body: "Its hours go back to the all-day Mix. The programme rebuilds after the next 6 hours.",
      confirmLabel: "Delete block",
      danger: true,
    });
    if (!ok) return;
    await save(() => deleteStudioBlock(channel.id, id));
    setEditing((cur) => (cur?.id === id ? null : cur));
  }

  const phoneBlocks = useMemo(
    () =>
      blocks.flatMap((b) =>
        blockSegments(b)
          .filter((seg) => seg.day === phoneDay)
          .map((seg) => ({ block: b, seg })),
      ),
    [blocks, phoneDay],
  );

  const editor = editing ? (
    <BlockEditor
      key={editing.id || "new"}
      editing={editing}
      sources={sources}
      onChange={(block) => setEditing({ ...editing, block })}
      onClose={() => setEditing(null)}
      onDone={() => void commit(editing)}
      onDelete={
        editing.id
          ? () => void remove(editing.id as string, blockName(editing.block))
          : () => setEditing(null)
      }
      onDuplicate={(days) => void duplicate(editing.block, days)}
    />
  ) : null;

  return (
    <div className="lss" data-testid="lst-schedule">
      <div className="lsp-head lss-desk">
        <div>
          <h3 className="lst-h3">Schedule</h3>
          <p className="lst-mut">
            Drag across the grid to draw a block. Outside blocks the channel plays an all-day Mix of
            the whole pool.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-md lsp-add"
          data-testid="lss-add"
          onClick={() => startNew(now.day)}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            add
          </span>
          Add block
        </button>
      </div>

      <WeekGrid
        blocks={blocks}
        sources={sources}
        editing={editing}
        now={now}
        onDraw={(day, start, end) => startNew(day, start, end)}
        onOpen={edit}
        editor={phone ? null : editor}
      />

      <div className="lss-legend lst-mut lss-desk">
        <span>
          <i className="lss-swatch lss-swatch--mix" aria-hidden="true" />
          All-day Mix
        </span>
        <span>
          <i className="lss-swatch lss-swatch--now" aria-hidden="true" />
          Now
        </span>
        <span className="lss-legend-end">Times are the household time zone</span>
      </div>

      {/* Phone: one day at a time. */}
      <div className="lss-phone" data-testid="lss-phone">
        <div className="lss-daychips" role="tablist" aria-label="Day">
          {DAY_LETTER.map((letter, i) => (
            <button
              key={DAY_LONG[i]}
              type="button"
              role="tab"
              aria-selected={phoneDay === i}
              aria-label={DAY_LONG[i]}
              className={`lsp-chip lsa-chip${phoneDay === i ? " is-on" : ""}`}
              onClick={() => setPhoneDay(i)}
            >
              {letter}
            </button>
          ))}
        </div>
        <div className="lss-phone-h">
          <b>{DAY_LONG[phoneDay]}</b>
          <span className="lst-mut">
            {phoneBlocks.length === 1 ? "1 block" : `${phoneBlocks.length} blocks`} · rest is
            all-day Mix
          </span>
        </div>
        <div className="lss-day" style={{ height: PHONE_HOUR * 24 }}>
          {Array.from({ length: 24 }, (_, h) => (
            <div
              key={h}
              className={`lss-day-line${h % 3 === 0 ? " is-major" : ""}`}
              style={{ top: h * PHONE_HOUR }}
            >
              {h % 3 === 0 ? <span className="lst-mono lst-mut3">{hourLabel(h)}</span> : null}
            </div>
          ))}
          <div className="lss-day-mix" aria-hidden="true" />
          {phoneBlocks.map(({ block, seg }) => (
            <button
              key={`${block.id}-${seg.continued ? "c" : "s"}`}
              type="button"
              className="lss-day-block"
              data-testid={`lss-phone-block-${block.id}`}
              style={{
                top: (seg.start / 60) * PHONE_HOUR,
                height: Math.max(PHONE_HOUR, ((seg.end - seg.start) / 60) * PHONE_HOUR),
                ...blockFill(block, sources),
              }}
              onClick={() => edit(block)}
            >
              <b>{blockName(block)}</b>
              <span>
                {PATTERN_LABEL[block.pattern]} · {blockSourcesLabel(block, sources)}
              </span>
            </button>
          ))}
        </div>
        <button
          type="button"
          className="btn btn-primary lss-fab"
          data-testid="lss-add-phone"
          onClick={() => startNew(phoneDay)}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            add
          </span>
          Add block
        </button>
        {editing && phone ? <div className="lss-sheet-wrap">{editor}</div> : null}
      </div>

      {/* The block list repeats the grid for keyboard and screen-reader editing. */}
      <section className="lss-list" aria-label="Blocks" data-testid="lss-list">
        {blocks.length === 0 ? (
          <p className="lst-mut lss-list-empty">
            No blocks yet: the channel plays an all-day Mix of the whole pool.
          </p>
        ) : null}
        {blocks.map((block) => {
          const name = blockName(block);
          const index = sources.findIndex(
            (s) => s.id === (block.feature_source_id || block.source_ids[0]),
          );
          return (
            <div key={block.id} className="lss-row" data-testid={`lss-row-${block.id}`}>
              <span
                className="lst-dot"
                style={
                  index >= 0 ? { background: sourceColourVar(index) } : blockFill(block, sources)
                }
                aria-hidden="true"
              />
              <button type="button" className="lss-row-name" onClick={() => edit(block)}>
                {name}
              </button>
              <span className="lst-mut lss-row-days">{daysLabel(block.days)}</span>
              <span className="lst-mono lst-mut lss-row-time">
                {minuteRangeLabel(block.start_min, block.end_min)}
              </span>
              <span className="lsp-chip lss-row-pattern">{PATTERN_LABEL[block.pattern]}</span>
              <span className="lst-mut lss-row-src">{blockSourcesLabel(block, sources)}</span>
              <div className="lsp-more" data-lss-menu>
                <button
                  type="button"
                  className="lsb-ibtn"
                  aria-label={`More for ${name}`}
                  aria-haspopup="menu"
                  aria-expanded={menuFor === block.id}
                  data-testid={`lss-more-${block.id}`}
                  onClick={() => setMenuFor(menuFor === block.id ? null : block.id)}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    more_horiz
                  </span>
                </button>
                {menuFor === block.id ? (
                  <div className="lsb-menu" role="menu">
                    <button
                      type="button"
                      role="menuitem"
                      className="account-menu-item"
                      data-testid={`lss-edit-${block.id}`}
                      onClick={() => edit(block)}
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        edit
                      </span>
                      Edit block
                    </button>
                    <div className="account-menu-sep" role="separator" />
                    <button
                      type="button"
                      role="menuitem"
                      className="account-menu-item"
                      data-tone="danger"
                      data-testid={`lss-delete-${block.id}`}
                      onClick={() => void remove(block.id, name)}
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        delete
                      </span>
                      Delete block
                    </button>
                  </div>
                ) : null}
              </div>
            </div>
          );
        })}
      </section>
      {modal}
    </div>
  );
}

function WeekGrid({
  blocks,
  sources,
  editing,
  now,
  onDraw,
  onOpen,
  editor,
}: {
  blocks: StudioBlock[];
  sources: StudioSource[];
  editing: Editing | null;
  now: { day: number; minute: number };
  onDraw: (day: number, start: number, end: number) => void;
  onOpen: (block: StudioBlock) => void;
  editor: React.ReactNode;
}) {
  const wrap = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(820);
  const [drawing, setDrawing] = useState<{ day: number; from: number; to: number } | null>(null);

  useEffect(() => {
    const el = wrap.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(() => setWidth(el.clientWidth || 820));
    observer.observe(el);
    setWidth(el.clientWidth || 820);
    return () => observer.disconnect();
  }, []);

  const lane = Math.max(1, width - LABEL_COL);
  const x = (minute: number) => LABEL_COL + (minute / 1440) * lane;

  function minuteAt(clientX: number): number {
    const rect = wrap.current?.getBoundingClientRect();
    if (!rect) return 0;
    return snapMinutes(((clientX - rect.left - LABEL_COL) / lane) * 1440);
  }

  function finish() {
    if (!drawing) return;
    const a = Math.min(drawing.from, drawing.to);
    const b = Math.max(drawing.from, drawing.to);
    setDrawing(null);
    if (b - a >= 15) onDraw(drawing.day, a, b);
    else onDraw(drawing.day, a, Math.min(1440, a + 120) % 1440 || 1440);
  }

  // Where the editor opens: under the block being edited (its first day), clamped to the grid.
  let editorStyle: CSSProperties | undefined;
  if (editing) {
    const seg = blockSegments(editing.block)[0];
    const day = seg ? seg.day : 0;
    const left = Math.min(
      Math.max(x(seg ? seg.start : 0) - 40, LABEL_COL),
      Math.max(LABEL_COL, width - 340),
    );
    editorStyle = { left, top: 18 + (day + 1) * ROW_H + 4 };
  }

  const segments = blocks.flatMap((b) => blockSegments(b).map((seg) => ({ block: b, seg })));
  const editingSegs = editing ? blockSegments(editing.block) : [];

  return (
    <div className="lss-gridwrap lss-desk">
      <div
        className="lss-grid"
        ref={wrap}
        style={{ height: 18 + 7 * ROW_H + 20 }}
        data-testid="lss-grid"
        onPointerMove={(e) => {
          if (drawing) setDrawing({ ...drawing, to: minuteAt(e.clientX) });
        }}
        onPointerUp={finish}
        onPointerCancel={() => setDrawing(null)}
      >
        {HOUR_LABELS.map((h) => (
          <span key={h} className="lst-mono lst-mut3 lss-hour" style={{ left: x(h * 60) }}>
            {hourLabel(h)}
          </span>
        ))}
        {Array.from({ length: 25 }, (_, h) => (
          <div
            key={h}
            className={`lss-vline${h % 3 === 0 ? " is-major" : ""}`}
            style={{ left: x(h * 60), height: 7 * ROW_H }}
            aria-hidden="true"
          />
        ))}
        {DAY_SHORT.map((day, i) => (
          <div
            key={day}
            className="lss-dayrow"
            style={{ top: 18 + i * ROW_H, height: ROW_H }}
            data-testid={`lss-day-${i}`}
          >
            <span className={`lss-dayname${i === now.day ? " is-today" : ""}`}>{day}</span>
            <div
              className="lss-lane"
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                (e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
                const m = minuteAt(e.clientX);
                setDrawing({ day: i, from: m, to: m });
              }}
            />
          </div>
        ))}
        {segments.map(({ block, seg }) => {
          const hidden = editing?.id === block.id;
          if (hidden) return null;
          return (
            <button
              key={`${block.id}-${seg.day}-${seg.continued ? "c" : "s"}`}
              type="button"
              className="lss-block"
              data-testid={`lss-block-${block.id}-${seg.day}`}
              title={`${blockName(block)} · ${minuteRangeLabel(block.start_min, block.end_min)}`}
              style={{
                left: x(seg.start) + 1,
                width: Math.max(8, x(seg.end) - x(seg.start) - 2),
                top: 18 + seg.day * ROW_H + 5,
                height: ROW_H - 10,
                ...blockFill(block, sources),
              }}
              onClick={() => onOpen(block)}
            >
              <b>{blockName(block)}</b>
              <span>{PATTERN_LABEL[block.pattern]}</span>
            </button>
          );
        })}
        {editingSegs.map((seg) => (
          <div
            key={`edit-${seg.day}-${seg.continued ? "c" : "s"}`}
            className="lss-block lss-block--editing"
            aria-hidden="true"
            style={{
              left: x(seg.start) + 1,
              width: Math.max(8, x(seg.end) - x(seg.start) - 2),
              top: 18 + seg.day * ROW_H + 5,
              height: ROW_H - 10,
              ...(editing ? blockFill(editing.block, sources) : {}),
            }}
          >
            {!seg.continued && editing ? (
              <span className="lst-mono">
                {minuteRangeLabel(editing.block.start_min, editing.block.end_min)}
              </span>
            ) : null}
          </div>
        ))}
        {drawing ? (
          <div
            className="lss-block lss-block--drawing"
            data-testid="lss-drawing"
            style={{
              left: x(Math.min(drawing.from, drawing.to)),
              width: Math.max(2, Math.abs(x(drawing.to) - x(drawing.from))),
              top: 18 + drawing.day * ROW_H + 5,
              height: ROW_H - 10,
            }}
          >
            <span className="lst-mono">
              {minuteRangeLabel(
                Math.min(drawing.from, drawing.to),
                Math.max(drawing.from, drawing.to),
              )}
            </span>
          </div>
        ) : null}
        <div
          className="lss-now"
          aria-hidden="true"
          style={{ left: x(now.minute), top: 18 + now.day * ROW_H, height: ROW_H }}
        />
        {editor ? (
          <div className="lss-pop" style={editorStyle}>
            {editor}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function BlockEditor({
  editing,
  sources,
  onChange,
  onClose,
  onDone,
  onDelete,
  onDuplicate,
}: {
  editing: Editing;
  sources: StudioSource[];
  onChange: (block: StudioBlockInput) => void;
  onClose: () => void;
  onDone: () => void;
  onDelete: () => void;
  onDuplicate: (days: string) => void;
}) {
  const block = editing.block;
  const [dupDays, setDupDays] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement | null>(null);
  const set = (patch: Partial<StudioBlockInput>) => onChange({ ...block, ...patch });
  const firstSource = block.feature_source_id || block.source_ids[0];
  const dotIndex = sources.findIndex((s) => s.id === firstSource);

  useEffect(() => {
    ref.current?.querySelector<HTMLInputElement>("input")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const sameTimes = block.start_min === block.end_min;
  const noDays = !block.days.includes("1");
  const invalid = sameTimes || noDays;

  function setPattern(pattern: StudioPattern) {
    if (pattern === "marathon") {
      set({ pattern, source_ids: block.source_ids.slice(0, 1), feature_source_id: "" });
    } else if (pattern === "feature") {
      set({ pattern });
    } else {
      set({ pattern, feature_source_id: "" });
    }
  }

  function toggleSource(id: string) {
    const has = block.source_ids.includes(id);
    set({ source_ids: has ? block.source_ids.filter((s) => s !== id) : [...block.source_ids, id] });
  }

  const sourceOption = (s: StudioSource) => (
    <option key={s.id} value={s.id}>
      {s.label || "Source"}
    </option>
  );

  return (
    <div
      className="lss-editor"
      role="dialog"
      aria-label={editing.id ? `Edit ${blockName(block)}` : "New block"}
      data-testid="lss-editor"
      ref={ref}
    >
      <div className="lss-editor-h">
        <span
          className="lst-dot"
          style={{ background: dotIndex >= 0 ? sourceColourVar(dotIndex) : "var(--pj-s3)" }}
          aria-hidden="true"
        />
        <input
          className="lss-editor-name"
          value={block.label}
          maxLength={60}
          placeholder={blockName({ ...block, label: "" })}
          aria-label="Block name"
          data-testid="lss-name"
          onChange={(e) => set({ label: e.target.value })}
        />
        <button type="button" className="lsb-ibtn" aria-label="Close" onClick={onClose}>
          <span className="material-symbols-outlined" aria-hidden="true">
            close
          </span>
        </button>
      </div>

      <div className="lst-eyebrow">Days</div>
      <div className="lss-days" role="group" aria-label="Days">
        {DAY_LETTER.map((letter, i) => (
          <button
            key={DAY_LONG[i]}
            type="button"
            aria-pressed={block.days[i] === "1"}
            aria-label={DAY_LONG[i]}
            data-testid={`lss-dayp-${i}`}
            className={`lsp-chip lsa-chip${block.days[i] === "1" ? " is-on" : ""}`}
            onClick={() => set({ days: toggleDay(block.days, i) })}
          >
            {letter}
          </button>
        ))}
      </div>
      <div className="lss-times">
        <input
          type="time"
          step={900}
          className="lst-inp lst-mono"
          aria-label="Starts"
          data-testid="lss-start"
          value={minuteToInput(block.start_min)}
          onChange={(e) => {
            const m = inputToMinute(e.target.value);
            if (m != null) set({ start_min: m });
          }}
        />
        <span className="lst-mut">to</span>
        <input
          type="time"
          step={900}
          className="lst-inp lst-mono"
          aria-label="Ends"
          data-testid="lss-end"
          value={minuteToInput(block.end_min)}
          onChange={(e) => {
            const m = inputToMinute(e.target.value);
            if (m != null) set({ end_min: m === 0 ? 1440 : m });
          }}
        />
      </div>
      {block.end_min < block.start_min && block.end_min > 0 ? (
        <p className="lst-mut3 lss-hint">Runs past midnight into the next day.</p>
      ) : null}

      <div className="lst-eyebrow">Pattern</div>
      <div className="lsp-seg" role="radiogroup" aria-label="Pattern">
        {PATTERNS.map((p) => (
          <button
            key={p}
            type="button"
            role="radio"
            aria-checked={block.pattern === p}
            className={block.pattern === p ? "is-on" : ""}
            data-testid={`lss-pattern-${p}`}
            onClick={() => setPattern(p)}
          >
            {PATTERN_LABEL[p]}
          </button>
        ))}
      </div>
      <p className="lst-mut lss-hint">{PATTERN_HELP[block.pattern]}</p>

      {block.pattern === "feature" ? (
        <div className="lss-pick">
          <label className="lss-field">
            <span className="lst-mut">Feature from</span>
            <select
              className="lst-inp lst-select"
              value={block.feature_source_id}
              data-testid="lss-feature-from"
              onChange={(e) => set({ feature_source_id: e.target.value })}
            >
              <option value="">Whole pool</option>
              {sources.map(sourceOption)}
            </select>
          </label>
          <label className="lss-field">
            <span className="lst-mut">Then</span>
            <select
              className="lst-inp lst-select"
              value={block.source_ids[0] || ""}
              data-testid="lss-then"
              onChange={(e) => set({ source_ids: e.target.value ? [e.target.value] : [] })}
            >
              <option value="">Whole pool</option>
              {sources.map(sourceOption)}
            </select>
          </label>
        </div>
      ) : block.pattern === "marathon" ? (
        <label className="lss-field">
          <span className="lst-mut">Show</span>
          <select
            className="lst-inp lst-select"
            value={block.source_ids[0] || ""}
            data-testid="lss-marathon"
            onChange={(e) => set({ source_ids: e.target.value ? [e.target.value] : [] })}
          >
            <option value="">Whole pool</option>
            {sources.map(sourceOption)}
          </select>
        </label>
      ) : (
        <div className="lss-pick" role="group" aria-label="Plays from">
          <span className="lst-mut">From</span>
          <div className="lsa-chips">
            <button
              type="button"
              aria-pressed={block.source_ids.length === 0}
              className={`lsp-chip lsa-chip${block.source_ids.length === 0 ? " is-on" : ""}`}
              onClick={() => set({ source_ids: [] })}
            >
              Whole pool
            </button>
            {sources.map((s, i) => (
              <button
                key={s.id}
                type="button"
                aria-pressed={block.source_ids.includes(s.id)}
                data-testid={`lss-src-${s.id}`}
                className={`lsp-chip lsa-chip${block.source_ids.includes(s.id) ? " is-on" : ""}`}
                onClick={() => toggleSource(s.id)}
              >
                <span className="lst-dot" style={{ background: sourceColourVar(i) }} />
                {s.label || "Source"}
              </button>
            ))}
          </div>
        </div>
      )}

      {dupDays != null ? (
        <div className="lss-dup" role="group" aria-label="Duplicate to">
          <span className="lst-mut">Copy to</span>
          <div className="lss-days">
            {DAY_LETTER.map((letter, i) => (
              <button
                key={DAY_LONG[i]}
                type="button"
                aria-pressed={dupDays[i] === "1"}
                aria-label={DAY_LONG[i]}
                data-testid={`lss-dupday-${i}`}
                className={`lsp-chip lsa-chip${dupDays[i] === "1" ? " is-on" : ""}`}
                onClick={() => setDupDays(toggleDay(dupDays, i))}
              >
                {letter}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={!dupDays.includes("1")}
            data-testid="lss-dup-go"
            onClick={() => {
              onDuplicate(dupDays);
              setDupDays(null);
            }}
          >
            Copy
          </button>
        </div>
      ) : null}

      {invalid ? (
        <p className="lss-hint lst-error" role="alert">
          {noDays ? "Pick at least one day." : "A block needs a different start and end."}
        </p>
      ) : null}

      <div className="lss-editor-foot">
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          data-testid="lss-delete"
          onClick={onDelete}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            delete
          </span>
          {editing.id ? "Delete block" : "Discard"}
        </button>
        {editing.id ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="lss-dup"
            onClick={() => setDupDays(dupDays == null ? "0000000" : null)}
          >
            Duplicate to…
          </button>
        ) : null}
        <button
          type="button"
          className="btn btn-primary btn-sm lss-done"
          data-testid="lss-done"
          disabled={invalid}
          onClick={onDone}
        >
          Done
        </button>
      </div>
    </div>
  );
}
