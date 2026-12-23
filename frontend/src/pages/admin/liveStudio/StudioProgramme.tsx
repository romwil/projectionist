import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  addStudioSpecial,
  getStudioProgramme,
  rebuildStudioChannel,
  studioAiringAction,
  studioPickerTitles,
  studioSwapOptions,
  type StudioAiring,
  type StudioAiringAction,
  type StudioPattern,
  type StudioPickerTitle,
  type StudioSpecialInput,
  type StudioSwapOption,
} from "../../../api/liveStudio";
import useMediaQuery from "../../../hooks/useMediaQuery";
import {
  AIRING_ACTION_LABEL,
  PATTERN_LABEL,
  airingHeadline,
  airingMeta,
  clockAmPm,
  editsSummary,
  inputToMinute,
  programmeDays,
  rebuildAtLabel,
  replayOrder,
  runtimeLabel,
  sourceColourVar,
  swapFitLabel,
} from "../../../lib/liveStudio";
import { toast } from "../../../lib/toast";
import { useStudio } from "./studioContext";

/** Studio · Programme (design/boards/live-studio/programme.html). */

const DAY_MS = 24 * 3600_000;
const SEARCH_MS = 300;

type PendingEdit = {
  airing_id: string;
  action: StudioAiringAction;
  rating_key?: string;
  at_ms: number;
  /** What the row shows until Save: the swapped-in title, or the original's title. */
  swap?: StudioSwapOption;
  was?: string;
  shift_ms: number;
};

type PendingSpecial = StudioSpecialInput & { key: string; at_ms: number; duration_ms: number };

function specialFromAiring(airing: StudioAiring): boolean {
  return airing.kind === "special" || String(airing.block_id || "").startsWith("special:");
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong.";
}

export default function StudioProgramme() {
  const { channel, save, setDraft } = useStudio();
  const phone = useMediaQuery("(max-width: 760px)");
  const [now] = useState(() => Date.now());
  const days = useMemo(() => programmeDays(now, 14), [now]);
  const [day, setDay] = useState(0);
  const [airings, setAirings] = useState<StudioAiring[] | null>(null);
  const [lockedUntil, setLockedUntil] = useState(now + 6 * 3600_000);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [edits, setEdits] = useState<Map<string, PendingEdit>>(() => new Map());
  const [specials, setSpecials] = useState<PendingSpecial[]>([]);
  const [swapFor, setSwapFor] = useState<string | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);
  const [sheetFor, setSheetFor] = useState<string | null>(null);
  const [specialOpen, setSpecialOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      const result = await getStudioProgramme(channel.id, now, days[days.length - 1].end);
      setAirings(result.airings);
      setLockedUntil(result.locked_until_ms);
      setLoadError(null);
    } catch (err) {
      setLoadError(errorText(err));
    }
  }, [channel.id, now, days]);

  // Reload when the programme changes underneath (a rebuild finished, an edit saved).
  const builtTo = channel.programme_until_ms;
  const jobState = channel.job?.state;
  useEffect(() => {
    void load();
  }, [load, builtTo, jobState]);

  const sourceIndex = useMemo(
    () => new Map(channel.sources.map((s, i) => [s.id, i])),
    [channel.sources],
  );

  const editList = useMemo(() => [...edits.values()], [edits]);
  const pendingCount = editList.length + specials.length;

  // The preview pane replays unsaved edits on the server (latest first) and shows the result.
  useEffect(() => {
    if (!pendingCount) {
      setDraft(null);
      return;
    }
    setDraft({
      airing_edits: replayOrder(editList).map((e) => ({
        airing_id: e.airing_id,
        action: e.action,
        ...(e.rating_key ? { rating_key: e.rating_key } : {}),
      })),
      specials: specials.map(({ key: _key, at_ms: _at, duration_ms: _d, ...rest }) => rest),
    });
  }, [editList, specials, pendingCount, setDraft]);

  useEffect(() => () => setDraft(null), [setDraft]);

  useEffect(() => {
    if (!menuFor) return undefined;
    const close = (event: Event) => {
      if (
        event instanceof MouseEvent &&
        (event.target as HTMLElement)?.closest?.("[data-lsg-menu]")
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

  function setEdit(airing: StudioAiring, edit: Omit<PendingEdit, "airing_id" | "at_ms"> | null) {
    setEdits((prev) => {
      const next = new Map(prev);
      if (edit) next.set(airing.id, { ...edit, airing_id: airing.id, at_ms: airing.starts_at_ms });
      else next.delete(airing.id);
      return next;
    });
  }

  function act(airing: StudioAiring, action: StudioAiringAction) {
    setMenuFor(null);
    const current = edits.get(airing.id);
    if (current?.action === action) {
      setEdit(airing, null);
      return;
    }
    const length = airing.ends_at_ms - airing.starts_at_ms;
    setEdit(airing, {
      action,
      shift_ms: action === "skip" || action === "air-next" ? length : 0,
    });
    if (action !== "swap") setSwapFor(null);
  }

  function pickSwap(airing: StudioAiring, option: StudioSwapOption) {
    if (option.original) {
      setEdit(airing, null);
      return;
    }
    setEdit(airing, {
      action: "swap",
      rating_key: option.rating_key,
      swap: option,
      was: airingHeadline(airing),
      shift_ms: Math.abs(option.delta_ms),
    });
  }

  function discard() {
    setEdits(new Map());
    setSpecials([]);
    setSwapFor(null);
  }

  async function saveAll() {
    const ordered = replayOrder(editList);
    const queued = [...specials];
    const done = await save(async () => {
      for (const edit of ordered) {
        await studioAiringAction(channel.id, edit.airing_id, edit.action, edit.rating_key || "");
      }
      for (const special of queued) {
        const { key: _key, at_ms: _at, duration_ms: _d, ...body } = special;
        await addStudioSpecial(channel.id, body);
      }
      return true;
    });
    if (done) {
      discard();
      toast({ text: "Saved to the programme.", tone: "success" });
    }
    await load();
  }

  async function rebuildFromHere() {
    const result = await save(() => rebuildStudioChannel(channel.id));
    if (result)
      toast({
        text: `Rebuilding after ${clockAmPm(lockedUntil)}; the locked hours stay as they are.`,
        tone: "info",
      });
  }

  const selected = days[day];
  const dayAirings = (airings || []).filter(
    (a) => a.starts_at_ms < selected.end && a.ends_at_ms > selected.start && a.ends_at_ms > now,
  );
  const daySpecials = specials.filter((s) => s.at_ms >= selected.start && s.at_ms < selected.end);
  type Row =
    | { kind: "airing"; at: number; airing: StudioAiring }
    | { kind: "special"; at: number; special: PendingSpecial }
    | { kind: "lock"; at: number };
  const rows: Row[] = [
    ...dayAirings.map((a) => ({ kind: "airing" as const, at: a.starts_at_ms, airing: a })),
    ...daySpecials.map((s) => ({ kind: "special" as const, at: s.at_ms, special: s })),
  ];
  const lockInDay = lockedUntil > selected.start && lockedUntil < selected.end;
  if (lockInDay) rows.push({ kind: "lock", at: Math.max(now, selected.start) + 1 });
  rows.sort((a, b) => a.at - b.at || (a.kind === "lock" ? 1 : -1));
  // The lock note sits right after what's on now.
  if (lockInDay) {
    const lockIndex = rows.findIndex((r) => r.kind === "lock");
    const onNow = rows.findIndex(
      (r) => r.kind === "airing" && r.airing.starts_at_ms <= now && r.airing.ends_at_ms > now,
    );
    if (onNow >= 0 && lockIndex >= 0 && lockIndex !== onNow + 1) {
      const [lock] = rows.splice(lockIndex, 1);
      rows.splice(onNow + 1, 0, lock);
    }
  }

  const summaryItems = [
    ...editList.map((e) => ({ label: AIRING_ACTION_LABEL[e.action], at_ms: e.at_ms })),
    ...specials.map((s) => ({ label: "Special", at_ms: s.at_ms })),
  ];
  const shiftMin = Math.round(
    Math.max(0, ...editList.map((e) => e.shift_ms), ...specials.map((s) => s.duration_ms)) / 60000,
  );

  function renderActions(airing: StudioAiring) {
    const edit = edits.get(airing.id);
    const pinned = edit
      ? edit.action === "pin" || (airing.pinned && edit.action !== "unpin")
      : airing.pinned;
    return (
      <div className="lsg-actions">
        <button
          type="button"
          className={`lsb-ibtn${pinned ? " is-on" : ""}`}
          title={pinned ? "Unpin" : "Pin"}
          aria-label={pinned ? `Unpin ${airingHeadline(airing)}` : `Pin ${airingHeadline(airing)}`}
          aria-pressed={pinned}
          data-testid={`lsg-pin-${airing.id}`}
          onClick={() => act(airing, airing.pinned ? "unpin" : "pin")}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            push_pin
          </span>
        </button>
        <button
          type="button"
          className={`lsb-ibtn${swapFor === airing.id ? " is-on" : ""}`}
          title="Swap"
          aria-label={`Swap ${airingHeadline(airing)}`}
          aria-expanded={swapFor === airing.id}
          data-testid={`lsg-swap-${airing.id}`}
          onClick={() => setSwapFor(swapFor === airing.id ? null : airing.id)}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            swap_horiz
          </span>
        </button>
        <button
          type="button"
          className={`lsb-ibtn${edit?.action === "skip" ? " is-on" : ""}`}
          title="Skip"
          aria-label={`Skip ${airingHeadline(airing)}`}
          aria-pressed={edit?.action === "skip"}
          data-testid={`lsg-skip-${airing.id}`}
          onClick={() => act(airing, "skip")}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            skip_next
          </span>
        </button>
        <div className="lsp-more" data-lsg-menu>
          <button
            type="button"
            className="lsb-ibtn"
            aria-label={`More for ${airingHeadline(airing)}`}
            aria-haspopup="menu"
            aria-expanded={menuFor === airing.id}
            data-testid={`lsg-more-${airing.id}`}
            onClick={() => setMenuFor(menuFor === airing.id ? null : airing.id)}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              more_horiz
            </span>
          </button>
          {menuFor === airing.id ? (
            <div className="lsb-menu" role="menu">
              <button
                type="button"
                role="menuitem"
                className="account-menu-item"
                data-testid={`lsg-airnext-${airing.id}`}
                onClick={() => act(airing, "air-next")}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  skip_next
                </span>
                Air next
              </button>
              {edit ? (
                <button
                  type="button"
                  role="menuitem"
                  className="account-menu-item"
                  onClick={() => {
                    setMenuFor(null);
                    setEdit(airing, null);
                  }}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    undo
                  </span>
                  Undo this edit
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    );
  }

  function renderAiring(airing: StudioAiring) {
    const edit = edits.get(airing.id);
    const locked = airing.starts_at_ms < lockedUntil;
    const onNow = airing.starts_at_ms <= now && airing.ends_at_ms > now;
    const flex = airing.kind === "flex";
    const special = specialFromAiring(airing);
    const idx = airing.source_id ? sourceIndex.get(airing.source_id) : undefined;
    const swap = edit?.action === "swap" ? edit.swap : undefined;
    const headline = swap ? swap.show_title || swap.title : airingHeadline(airing);
    const meta = swap
      ? [
          swap.season != null && swap.episode != null
            ? `S${swap.season} E${swap.episode}`
            : swap.year,
          runtimeLabel(swap.duration_ms),
        ]
          .filter(Boolean)
          .join(" · ")
      : airingMeta(airing);
    let why = airing.why || "";
    if (swap) why = `Was “${edit?.was}”; swapped by you (unsaved).`;
    else if (edit?.action === "skip") why = "Skipped by you (unsaved). The next title moves up.";
    else if (edit?.action === "air-next")
      why = `Airs next, at ${clockAmPm(lockedUntil)} or the first slot after (unsaved).`;
    else if (edit?.action === "pin")
      why = "Pinned by you (unsaved). It survives the nightly rebuild.";
    else if (edit?.action === "unpin") why = "Unpinned by you (unsaved).";
    const canEdit = !locked && !flex && !onNow;
    return (
      <div
        key={airing.id}
        className={`lsg-row${edit?.action === "skip" ? " is-skipped" : ""}${flex ? " is-flex" : ""}${
          canEdit && phone ? " is-tappable" : ""
        }`}
        data-testid={`lsg-row-${airing.id}`}
        {...(canEdit && phone
          ? {
              role: "button",
              tabIndex: 0,
              onClick: () => setSheetFor(airing.id),
              onKeyDown: (e: React.KeyboardEvent) => {
                if (e.key === "Enter") setSheetFor(airing.id);
              },
            }
          : {})}
      >
        <span className="lst-mono lsg-time">{clockAmPm(airing.starts_at_ms)}</span>
        <span
          className="lsg-bar"
          aria-hidden="true"
          style={{
            background:
              idx != null ? sourceColourVar(idx) : special ? "var(--pj-accent)" : "var(--pj-s3)",
          }}
        />
        <div className="lsg-copy">
          <div className="lsg-line">
            <b className="lsg-title">{headline}</b>
            <span className="lst-mut lsg-meta">{meta}</span>
          </div>
          {why && !flex ? <div className="lst-why lsg-why">{why}</div> : null}
        </div>
        <div className="lsg-end">
          {onNow ? (
            <span
              className="kit-pill kit-pill--live lsg-pill"
              data-testid={`lsg-onnow-${airing.id}`}
            >
              On now
            </span>
          ) : null}
          {special && !edit ? (
            <span className="kit-pill lsg-pill">
              <span className="material-symbols-outlined" aria-hidden="true">
                celebration
              </span>
              Special
            </span>
          ) : null}
          {airing.pinned && !edit && !special ? (
            <span className="kit-pill lsg-pill">
              <span className="material-symbols-outlined" aria-hidden="true">
                push_pin
              </span>
              Pinned
            </span>
          ) : null}
          {edit ? (
            <span
              className="kit-pill kit-pill--warn lsg-pill"
              data-testid={`lsg-edited-${airing.id}`}
            >
              Edited
            </span>
          ) : null}
          {locked && !onNow && !flex ? (
            <span
              className="material-symbols-outlined lst-mut3 lsg-lock"
              title="Locked"
              aria-label="Locked"
              data-testid={`lsg-locked-${airing.id}`}
            >
              lock
            </span>
          ) : null}
          {canEdit && !phone ? renderActions(airing) : null}
        </div>
        {swapFor === airing.id && canEdit && !phone ? (
          <SwapPanel
            channelId={channel.id}
            airing={airing}
            chosen={edit?.action === "swap" ? edit.rating_key : undefined}
            sourceIndex={sourceIndex}
            onPick={(option) => pickSwap(airing, option)}
          />
        ) : null}
      </div>
    );
  }

  function renderSpecial(special: PendingSpecial) {
    return (
      <div key={special.key} className="lsg-row" data-testid={`lsg-special-${special.key}`}>
        <span className="lst-mono lsg-time">{clockAmPm(special.at_ms)}</span>
        <span className="lsg-bar" aria-hidden="true" style={{ background: "var(--pj-accent)" }} />
        <div className="lsg-copy">
          <div className="lsg-line">
            <b className="lsg-title">{special.title || "Special"}</b>
            <span className="lst-mut lsg-meta">Special · {runtimeLabel(special.duration_ms)}</span>
          </div>
          <div className="lst-why lsg-why">{special.why || "Special added by you"} (unsaved).</div>
        </div>
        <div className="lsg-end">
          <span className="kit-pill lsg-pill">
            <span className="material-symbols-outlined" aria-hidden="true">
              celebration
            </span>
            Special
          </span>
          <span className="kit-pill kit-pill--warn lsg-pill">Edited</span>
          <button
            type="button"
            className="lsb-ibtn"
            aria-label="Remove this special"
            onClick={() => setSpecials((prev) => prev.filter((s) => s.key !== special.key))}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>
      </div>
    );
  }

  const sheetAiring = sheetFor ? (airings || []).find((a) => a.id === sheetFor) : null;
  const rebuildAt = rebuildAtLabel(String(channel.rules?.rebuild_at || "04:00")).replace(" AM", "");

  return (
    <div className="lsg" data-testid="lst-programme">
      <div className="lsp-head">
        <div>
          <h3 className="lst-h3">Programme</h3>
          <p className="lst-mut">
            The next 14 days, rebuilt nightly at {rebuildAt}. Pins, swaps and specials survive the
            rebuild.
          </p>
        </div>
        <div className="lsg-head-end">
          <button
            type="button"
            className="btn btn-secondary btn-md"
            data-testid="lsg-add-special"
            onClick={() => setSpecialOpen(true)}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              celebration
            </span>
            <span className="lsp-desk">Add special</span>
            <span className="lsp-phone">Special</span>
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-md lsp-desk"
            data-testid="lsg-rebuild"
            onClick={() => void rebuildFromHere()}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              refresh
            </span>
            Rebuild from here
          </button>
        </div>
      </div>

      <div className="lsg-days" role="tablist" aria-label="Day">
        {days.map((d, i) => (
          <button
            key={d.start}
            type="button"
            role="tab"
            aria-selected={day === i}
            className={`lsg-day${day === i ? " is-on" : ""}`}
            data-testid={`lsg-day-${i}`}
            onClick={() => setDay(i)}
          >
            <span className="lst-eyebrow">{d.weekday}</span>
            <span className="lst-mono">{d.date}</span>
          </button>
        ))}
      </div>

      <div className="lsg-card" data-testid="lsg-list">
        {loadError ? (
          <p className="lst-error lsg-empty" role="alert">
            {loadError}
          </p>
        ) : airings == null ? (
          <p className="lst-mut lsg-empty">Loading the programme…</p>
        ) : rows.length === 0 ? (
          <p className="lst-mut lsg-empty">
            Nothing built for this day yet. Rebuild, or wait for tonight’s rebuild.
          </p>
        ) : (
          rows.map((row) =>
            row.kind === "airing" ? (
              renderAiring(row.airing)
            ) : row.kind === "special" ? (
              renderSpecial(row.special)
            ) : (
              <div key="lock" className="lsg-lock-note lst-mut" data-testid="lsg-lock-note">
                <span className="material-symbols-outlined" aria-hidden="true">
                  lock
                </span>
                Next 6 hours are locked, so the guide people already saw stays true.
                <span className="lsg-unlocks">Unlocks {clockAmPm(lockedUntil)}</span>
              </div>
            ),
          )
        )}
      </div>

      {pendingCount ? (
        <div
          className="lsg-savebar"
          role="region"
          aria-label="Unsaved edits"
          data-testid="lsg-savebar"
        >
          <span className="kit-pill kit-pill--warn">
            {pendingCount === 1 ? "1 edit" : `${pendingCount} edits`}
          </span>
          <span className="lsg-savebar-text">
            {editsSummary(summaryItems)}{" "}
            {shiftMin ? (
              <span className="lst-mut">Later airings shift by up to {shiftMin} min.</span>
            ) : null}
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-md"
            data-testid="lsg-discard"
            onClick={discard}
          >
            Discard
          </button>
          <button
            type="button"
            className="btn btn-primary btn-md"
            data-testid="lsg-save"
            onClick={() => void saveAll()}
          >
            Save to programme
          </button>
        </div>
      ) : null}

      {sheetAiring ? (
        <AiringSheet
          airing={sheetAiring}
          channelId={channel.id}
          sourceIndex={sourceIndex}
          edit={edits.get(sheetAiring.id)}
          onAct={(action) => {
            act(sheetAiring, action);
            if (action !== "swap") setSheetFor(null);
          }}
          onPick={(option) => {
            pickSwap(sheetAiring, option);
            setSheetFor(null);
          }}
          onClose={() => setSheetFor(null)}
        />
      ) : null}

      {specialOpen ? (
        <SpecialDialog
          days={days}
          lockedUntil={lockedUntil}
          sources={channel.sources}
          onClose={() => setSpecialOpen(false)}
          onAdd={(special) => {
            setSpecials((prev) => [...prev, special]);
            setSpecialOpen(false);
            const index = days.findIndex((d) => special.at_ms >= d.start && special.at_ms < d.end);
            if (index >= 0) setDay(index);
          }}
        />
      ) : null}
    </div>
  );
}

function useSwapOptions(channelId: string, airingId: string, query: string) {
  const [options, setOptions] = useState<StudioSwapOption[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(
      () => {
        studioSwapOptions(channelId, airingId, query.trim(), controller.signal)
          .then((result) => {
            setOptions(result.options);
            setError(null);
          })
          .catch((err) => {
            if (!controller.signal.aborted) setError(errorText(err));
          });
      },
      query ? SEARCH_MS : 0,
    );
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [channelId, airingId, query]);
  return { options, error };
}

function SwapPanel({
  channelId,
  airing,
  chosen,
  sourceIndex,
  onPick,
}: {
  channelId: string;
  airing: StudioAiring;
  chosen?: string;
  sourceIndex: Map<string, number>;
  onPick: (option: StudioSwapOption) => void;
}) {
  const [query, setQuery] = useState("");
  const { options, error } = useSwapOptions(channelId, airing.id, query);
  const current = chosen || airing.rating_key || "";
  return (
    <div className="lsg-swap" data-testid={`lsg-swap-panel-${airing.id}`}>
      <div className="lst-eyebrow">Swap with · same source, fits the slot</div>
      {error ? (
        <p className="lst-error">{error}</p>
      ) : options == null ? (
        <p className="lst-mut">Finding titles…</p>
      ) : (
        <ul className="lsg-swap-list" role="listbox" aria-label="Swap with">
          {options.map((option) => {
            const idx = option.source_id ? sourceIndex.get(option.source_id) : undefined;
            const on = option.rating_key === current;
            return (
              <li key={option.rating_key}>
                <button
                  type="button"
                  role="option"
                  aria-selected={on}
                  disabled={Boolean(option.blocked)}
                  className={`lsg-swap-opt${on ? " is-on" : ""}`}
                  data-testid={`lsg-opt-${option.rating_key}`}
                  onClick={() => onPick(option)}
                >
                  <span
                    className="lst-dot"
                    aria-hidden="true"
                    style={{ background: idx != null ? sourceColourVar(idx) : "var(--pj-s3)" }}
                  />
                  <span className="lsg-swap-copy">
                    <span className="lsg-swap-t">{option.show_title || option.title}</span>
                    <span className="lst-mut">
                      {option.blocked
                        ? option.blocked
                        : [
                            option.season != null && option.episode != null
                              ? `S${option.season} E${option.episode}`
                              : option.year,
                            runtimeLabel(option.duration_ms),
                            swapFitLabel(option),
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                    </span>
                  </span>
                  {on ? (
                    <span className="material-symbols-outlined" aria-hidden="true">
                      check
                    </span>
                  ) : null}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      <label className="lsa-search-inp lst-inp lsg-swap-search">
        <span className="material-symbols-outlined" aria-hidden="true">
          search
        </span>
        <input
          value={query}
          placeholder="Pick any title…"
          aria-label="Pick any title"
          data-testid={`lsg-swap-search-${airing.id}`}
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
    </div>
  );
}

function AiringSheet({
  airing,
  channelId,
  sourceIndex,
  edit,
  onAct,
  onPick,
  onClose,
}: {
  airing: StudioAiring;
  channelId: string;
  sourceIndex: Map<string, number>;
  edit?: PendingEdit;
  onAct: (action: StudioAiringAction) => void;
  onPick: (option: StudioSwapOption) => void;
  onClose: () => void;
}) {
  const [swapping, setSwapping] = useState(false);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  const actions: { id: StudioAiringAction; icon: string; label: string }[] = [
    {
      id: airing.pinned ? "unpin" : "pin",
      icon: "push_pin",
      label: airing.pinned ? "Unpin" : "Pin",
    },
    { id: "swap", icon: "swap_horiz", label: "Swap" },
    { id: "skip", icon: "skip_next", label: "Skip" },
    { id: "air-next", icon: "skip_next", label: "Air next" },
  ];
  return (
    <div className="lsa-scrim" onClick={onClose} data-testid="lsg-sheet-scrim">
      <div
        className="lsg-sheet"
        role="dialog"
        aria-label={airingHeadline(airing)}
        data-testid="lsg-sheet"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="lsg-sheet-h">
          <span className="lst-mono lst-mut">{clockAmPm(airing.starts_at_ms)}</span>
          <b>{airingHeadline(airing)}</b>
          <span className="lst-mut">{airingMeta(airing)}</span>
        </div>
        {swapping ? (
          <SwapPanel
            channelId={channelId}
            airing={airing}
            chosen={edit?.action === "swap" ? edit.rating_key : undefined}
            sourceIndex={sourceIndex}
            onPick={onPick}
          />
        ) : (
          <div className="lsg-sheet-actions">
            {actions.map((a) => (
              <button
                key={a.id}
                type="button"
                className={`btn btn-secondary btn-md${edit?.action === a.id ? " is-on" : ""}`}
                data-testid={`lsg-sheet-${a.id}`}
                onClick={() => (a.id === "swap" ? setSwapping(true) : onAct(a.id))}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  {a.icon}
                </span>
                {a.label}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function SpecialDialog({
  days,
  lockedUntil,
  sources,
  onClose,
  onAdd,
}: {
  days: { start: number; end: number; weekday: string; date: number }[];
  lockedUntil: number;
  sources: { id: string; label: string }[];
  onClose: () => void;
  onAdd: (special: PendingSpecial) => void;
}) {
  const [kind, setKind] = useState<"airing" | "takeover">("airing");
  const [dayIndex, setDayIndex] = useState(() => {
    const i = days.findIndex((d) => lockedUntil < d.end - 2 * 3600_000);
    return Math.max(0, i);
  });
  const [time, setTime] = useState("20:00");
  const [endTime, setEndTime] = useState("23:00");
  const [query, setQuery] = useState("");
  const [titles, setTitles] = useState<StudioPickerTitle[]>([]);
  const [picked, setPicked] = useState<StudioPickerTitle | null>(null);
  const [name, setName] = useState("");
  const [why, setWhy] = useState("");
  const [pattern, setPattern] = useState<StudioPattern>("mix");
  const [sourceIds, setSourceIds] = useState<string[]>([]);
  const [notify, setNotify] = useState(false);
  const dialog = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    dialog.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (kind !== "airing" || query.trim().length < 2) {
      setTitles([]);
      return undefined;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      studioPickerTitles(query.trim(), controller.signal)
        .then((result) => setTitles(result.titles))
        .catch(() => undefined);
    }, SEARCH_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [kind, query]);

  const startMin = inputToMinute(time);
  const endMin = inputToMinute(endTime);
  const start = startMin != null ? days[dayIndex].start + startMin * 60_000 : 0;
  let end = endMin != null ? days[dayIndex].start + endMin * 60_000 : 0;
  if (end && end <= start) end += DAY_MS;
  const tooSoon = start > 0 && start < lockedUntil;
  const ready =
    start > 0 &&
    !tooSoon &&
    (kind === "airing" ? picked != null : end > start && name.trim().length > 0);

  function add() {
    if (!ready) return;
    const key = `sp-${Date.now()}`;
    if (kind === "airing" && picked) {
      onAdd({
        key,
        kind,
        starts_at_ms: start,
        rating_key: picked.rating_key,
        title: name.trim() || picked.title,
        why: why.trim(),
        notify,
        at_ms: start,
        duration_ms: picked.duration_ms,
      });
    } else {
      onAdd({
        key,
        kind: "takeover",
        starts_at_ms: start,
        ends_at_ms: end,
        title: name.trim(),
        why: why.trim(),
        pattern,
        source_ids: sourceIds,
        notify,
        at_ms: start,
        duration_ms: end - start,
      });
    }
  }

  return (
    <div className="lsa-scrim" onClick={onClose}>
      <div
        className="lsa lsg-special"
        role="dialog"
        aria-modal="true"
        aria-labelledby="lsg-special-title"
        tabIndex={-1}
        ref={dialog}
        data-testid="lsg-special"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="lsa-head">
          <h2 className="lsa-title" id="lsg-special-title">
            Add special
          </h2>
          <button type="button" className="lsb-ibtn" aria-label="Close" onClick={onClose}>
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>
        <div className="lsa-body lsa-pad">
          <div className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="Kind of special">
            {(
              [
                ["airing", "One title"],
                ["takeover", "Takeover"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={kind === id}
                className={kind === id ? "is-on" : ""}
                data-testid={`lsg-special-kind-${id}`}
                onClick={() => setKind(id)}
              >
                {label}
              </button>
            ))}
          </div>
          <p className="lst-mut lss-hint">
            {kind === "airing"
              ? "One title at a set time, like a watch party. The airings around it move."
              : "A stretch of time with its own pattern and sources, like a holiday marathon."}
          </p>
          <div className="lsg-special-when">
            <label className="lss-field">
              <span className="lst-mut">Day</span>
              <select
                className="lst-inp lst-select"
                value={dayIndex}
                data-testid="lsg-special-day"
                onChange={(e) => setDayIndex(Number(e.target.value))}
              >
                {days.map((d, i) => (
                  <option key={d.start} value={i}>
                    {d.weekday} {d.date}
                  </option>
                ))}
              </select>
            </label>
            <label className="lss-field">
              <span className="lst-mut">Starts</span>
              <input
                type="time"
                step={900}
                className="lst-inp lst-mono"
                value={time}
                data-testid="lsg-special-time"
                onChange={(e) => setTime(e.target.value)}
              />
            </label>
            {kind === "takeover" ? (
              <label className="lss-field">
                <span className="lst-mut">Ends</span>
                <input
                  type="time"
                  step={900}
                  className="lst-inp lst-mono"
                  value={endTime}
                  data-testid="lsg-special-end"
                  onChange={(e) => setEndTime(e.target.value)}
                />
              </label>
            ) : null}
          </div>
          {tooSoon ? (
            <p className="lst-error lss-hint" role="alert">
              That’s inside the locked 6 hours. Pick {clockAmPm(lockedUntil)} or later.
            </p>
          ) : null}
          {kind === "airing" ? (
            <div className="lsg-special-title">
              <label className="lsa-search-inp lst-inp">
                <span className="material-symbols-outlined" aria-hidden="true">
                  search
                </span>
                <input
                  value={query}
                  placeholder="Find a movie…"
                  aria-label="Find a movie"
                  data-testid="lsg-special-search"
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
              <ul className="lsg-swap-list" role="listbox" aria-label="Movies">
                {titles.map((t) => (
                  <li key={t.rating_key}>
                    <button
                      type="button"
                      role="option"
                      aria-selected={picked?.rating_key === t.rating_key}
                      className={`lsg-swap-opt${picked?.rating_key === t.rating_key ? " is-on" : ""}`}
                      data-testid={`lsg-special-title-${t.rating_key}`}
                      onClick={() => setPicked(t)}
                    >
                      <span className="lsg-swap-copy">
                        <span className="lsg-swap-t">{t.title}</span>
                        <span className="lst-mut">
                          {[t.year, runtimeLabel(t.duration_ms)].filter(Boolean).join(" · ")}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <div className="lss-pick">
              <div className="lsp-seg" role="radiogroup" aria-label="Pattern">
                {(["mix", "marathon", "pairs", "feature"] as StudioPattern[]).map((p) => (
                  <button
                    key={p}
                    type="button"
                    role="radio"
                    aria-checked={pattern === p}
                    className={pattern === p ? "is-on" : ""}
                    onClick={() => setPattern(p)}
                  >
                    {PATTERN_LABEL[p]}
                  </button>
                ))}
              </div>
              <div className="lsa-chips">
                <button
                  type="button"
                  aria-pressed={sourceIds.length === 0}
                  className={`lsp-chip lsa-chip${sourceIds.length === 0 ? " is-on" : ""}`}
                  onClick={() => setSourceIds([])}
                >
                  Whole pool
                </button>
                {sources.map((s, i) => (
                  <button
                    key={s.id}
                    type="button"
                    aria-pressed={sourceIds.includes(s.id)}
                    className={`lsp-chip lsa-chip${sourceIds.includes(s.id) ? " is-on" : ""}`}
                    onClick={() =>
                      setSourceIds((prev) =>
                        prev.includes(s.id) ? prev.filter((x) => x !== s.id) : [...prev, s.id],
                      )
                    }
                  >
                    <span className="lst-dot" style={{ background: sourceColourVar(i) }} />
                    {s.label || "Source"}
                  </button>
                ))}
              </div>
            </div>
          )}
          <label className="lss-field">
            <span className="lst-mut">Name</span>
            <input
              className="lst-inp"
              value={name}
              maxLength={120}
              placeholder={kind === "airing" ? "Watch party: …" : "New Year’s marathon"}
              data-testid="lsg-special-name"
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="lss-field">
            <span className="lst-mut">Why it’s on</span>
            <input
              className="lst-inp"
              value={why}
              maxLength={200}
              placeholder="Shown in the guide, in the curator’s voice"
              data-testid="lsg-special-why"
              onChange={(e) => setWhy(e.target.value)}
            />
          </label>
          <label className="lsp-check">
            <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} />
            Tell the household in the bell
          </label>
        </div>
        <div className="lsa-foot">
          <span className="lsa-summary">
            {start ? `${days[dayIndex].weekday} ${days[dayIndex].date} · ${clockAmPm(start)}` : ""}
          </span>
          <div className="lsa-foot-end">
            <button type="button" className="btn btn-ghost btn-md" onClick={onClose}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary btn-md"
              disabled={!ready}
              data-testid="lsg-special-add"
              onClick={add}
            >
              Add to programme
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
