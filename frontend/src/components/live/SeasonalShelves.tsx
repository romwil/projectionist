import { useCallback, useEffect, useState, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";
import {
  applyHolidayRailCuration,
  getHolidayRail,
  proposeHolidayRailCuration,
  searchHolidayLibrary,
  setHolidayRailCuratorNote,
  setHolidayRailMix,
  setHolidayRailOrder,
  setHolidayRailTitle,
} from "../../api/client";
import Poster from "../Poster";
import {
  DEFAULT_ROLE_MIX,
  SHELF_PICK_ROLES,
  addShelfIdFirst,
  curateClickPlan,
  mixLine,
  moveShelfId,
  shelfPickRole,
  shelfRoleChip,
  shelfRoleLabel,
  visibleCuratedShelf,
} from "../../lib/seasonalShelves.js";

type ShelfItem = {
  id: number | string;
  name?: string;
};

type ShelfTitle = {
  id: number | string;
  title?: string;
  year?: number | string;
  genres?: unknown;
  poster_url?: string;
  curator_note?: string;
  why?: string;
  rail_role?: string;
  shelf_role?: string;
  role?: string;
  matched_because?: string;
};

type ShelfProposal = {
  theme: string;
  picks: Array<Record<string, unknown>>;
  applyPicks: Array<Record<string, unknown>>;
};

export type ShelfRail = {
  items?: ShelfTitle[];
  replaces_matches?: boolean;
  note?: string;
  theme?: string;
  role_mix?: Record<string, number>;
};

type ShelfMessage = { type: "error" | "success"; text: string };

type LibraryHit = {
  id: number | string;
  title?: string;
  year?: number | string;
};

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === "object" && err && "message" in err) {
    const message = (err as { message: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  return fallback;
}

function firstGenre(genres: unknown): string {
  let list: unknown = genres;
  if (typeof genres === "string") {
    try {
      list = JSON.parse(genres);
    } catch {
      list = genres.split(",");
    }
  }
  if (!Array.isArray(list)) return "";
  return String(list.find((g) => String(g || "").trim()) || "").trim();
}

/**
 * One holiday's Explore shelf, as drawn on design/boards/admin/holidays-desktop:
 * the theme card (the curator's line, the mix, Ask the curator to redo) and
 * the shelf rows (drag handle, poster, title line with its role chip, the
 * curator note, why it matched, Edit note / Not a fit). Proposals wait for the
 * owner's OK; titles come only from the household's library.
 */
export function ShelfEditor({
  item,
  onSaved,
  onRail,
}: {
  item: ShelfItem;
  onSaved?: () => void;
  /** The shelf as loaded, so the page can show its size. */
  onRail?: (rail: ShelfRail | null) => void;
}) {
  const [rail, setRailState] = useState<ShelfRail | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<ShelfMessage | null>(null);
  const [adding, setAdding] = useState(false);
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<LibraryHit[] | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [curateBusy, setCurateBusy] = useState(false);
  const [proposal, setProposal] = useState<ShelfProposal | null>(null);
  const [mix, setMix] = useState<Record<string, number>>(DEFAULT_ROLE_MIX);
  const [mixOpen, setMixOpen] = useState(false);
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  const setRail = useCallback(
    (next: ShelfRail | null) => {
      setRailState(next);
      onRail?.(next);
    },
    [onRail],
  );

  const loadRail = useCallback(async () => {
    try {
      const next = (await getHolidayRail(item.id)) as ShelfRail;
      setRail(next);
      if (next?.role_mix && Object.keys(next.role_mix).length) {
        setMix({ ...DEFAULT_ROLE_MIX, ...next.role_mix });
      }
    } catch (error: unknown) {
      setMessage({ type: "error", text: errorMessage(error, "Could not load this shelf.") });
    }
  }, [item.id, setRail]);

  useEffect(() => {
    loadRail();
  }, [loadRail]);

  const titles = visibleCuratedShelf(rail?.items, {
    replacesMatches: Boolean(rail?.replaces_matches),
  }) as ShelfTitle[];
  const ids = titles.map((row) => Number(row.id));

  async function run(task: () => Promise<void>, success?: string) {
    setBusy(true);
    setMessage(null);
    try {
      await task();
      if (success) setMessage({ type: "success", text: success });
    } catch (error: unknown) {
      setMessage({ type: "error", text: errorMessage(error, "That didn’t save.") });
    } finally {
      setBusy(false);
    }
  }

  const saveOrder = (nextIds: number[]) =>
    run(async () => {
      const result = (await setHolidayRailOrder(item.id, nextIds)) as { preview?: ShelfRail };
      if (result?.preview) setRail(result.preview);
    }, "Shelf order saved.");

  function askCurator() {
    setCurateBusy(true);
    void run(async () => {
      try {
        await setHolidayRailMix(item.id, mix);
        const result = (await proposeHolidayRailCuration(item.id, {
          limit: 10,
          role_mix: mix,
        })) as { picks?: unknown[]; theme?: string };
        const plan = curateClickPlan({ proposal: result });
        if (!plan.ok) throw new Error(plan.message);
        setProposal({
          theme: plan.theme,
          picks: (result.picks || []) as Array<Record<string, unknown>>,
          applyPicks: plan.applyPicks as Array<Record<string, unknown>>,
        });
      } finally {
        setCurateBusy(false);
      }
    });
  }

  function onHandleKey(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const delta = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
    if (!delta) return;
    event.preventDefault();
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    void saveOrder(moveShelfId(ids, index, delta));
  }

  const theme = String(proposal?.theme || rail?.theme || "").trim();

  return (
    <div className="hol-shelf" data-testid={`live-shelf-editor-${item.id}`}>
      <section className="hol-theme" data-testid={`live-shelf-theme-${item.id}`}>
        <div className="hol-theme-copy">
          <p className="hol-theme-kicker">{proposal ? "The curator proposes" : "This year's theme"}</p>
          <p className="hol-theme-line">
            {theme || "No theme yet. Ask the curator for one: a line that ties the shelf together."}
          </p>
          <button
            type="button"
            className="hol-theme-mix"
            aria-expanded={mixOpen}
            data-testid={`live-shelf-mix-toggle-${item.id}`}
            onClick={() => setMixOpen((open) => !open)}
          >
            {mixLine(mix)}
          </button>
          {mixOpen ? (
            <fieldset className="hol-mix" data-testid={`live-shelf-mix-${item.id}`}>
              <legend className="sr-only">Mix</legend>
              {SHELF_PICK_ROLES.map((role) => {
                const inputId = `live-shelf-mix-${item.id}-${role.replace(/\s+/g, "-").toLowerCase()}`;
                return (
                  <label key={role} htmlFor={inputId}>
                    <span>{role}</span>
                    <input
                      id={inputId}
                      type="number"
                      min={0}
                      max={16}
                      value={mix[role] ?? 0}
                      disabled={busy}
                      aria-label={`${role} picks`}
                      onChange={(event) =>
                        setMix((prev) => ({ ...prev, [role]: Math.max(0, Number(event.target.value) || 0) }))
                      }
                    />
                  </label>
                );
              })}
            </fieldset>
          ) : null}
        </div>
        <div className="hol-theme-actions">
          {proposal ? (
            <span className="hol-theme-buttons">
              <button
                type="button"
                className="primary"
                disabled={busy}
                data-testid={`live-shelf-apply-${item.id}`}
                onClick={() =>
                  void run(async () => {
                    const applied = (await applyHolidayRailCuration(item.id, proposal.applyPicks, {
                      theme: proposal.theme,
                    })) as { preview?: ShelfRail };
                    if (applied?.preview) setRail(applied.preview);
                    else await loadRail();
                    setProposal(null);
                    onSaved?.();
                  }, "Shelf updated. These picks are what Explore shows.")
                }
              >
                Use this shelf
              </button>
              <button
                type="button"
                className="ghost"
                disabled={busy}
                data-testid={`live-shelf-redo-${item.id}`}
                onClick={askCurator}
              >
                Redo
              </button>
              <button
                type="button"
                className="ghost"
                disabled={busy}
                data-testid={`live-shelf-cancel-${item.id}`}
                onClick={() => setProposal(null)}
              >
                Keep the current shelf
              </button>
            </span>
          ) : (
            <button
              type="button"
              className="primary"
              disabled={busy}
              aria-busy={curateBusy}
              data-testid={`live-shelf-curate-${item.id}`}
              onClick={askCurator}
            >
              {curateBusy
                ? "Asking the curator…"
                : rail?.theme
                  ? "Ask the curator to redo"
                  : "Ask the curator"}
            </button>
          )}
          <span className="hol-theme-note">Proposals wait for your OK</span>
        </div>
      </section>

      {message ? (
        <p
          className={`hol-message hol-message--${message.type}`}
          role={message.type === "error" ? "alert" : "status"}
          data-testid={`live-shelf-message-${item.id}`}
        >
          {message.text}
        </p>
      ) : null}

      {proposal ? (
        <ol className="hol-rows hol-rows--proposal" data-testid={`live-shelf-proposal-${item.id}`}>
          {proposal.picks.map((pick) => {
            const role = shelfPickRole(String(pick.role || pick.shelf_role || ""));
            const chip = shelfRoleChip(role);
            return (
              <li key={String(pick.library_item_id || pick.id)} className="hol-row hol-row--proposal">
                <span className="hol-row-handle" aria-hidden="true" />
                <Poster
                  className="hol-row-poster"
                  src={String(pick.poster_url || "") || null}
                  title={String(pick.title || "")}
                  itemId={String(pick.library_item_id || pick.id || "")}
                />
                <span className="hol-row-body">
                  <span className="hol-row-head">
                    <b className="hol-row-title">{String(pick.title || "Title")}</b>
                    {pick.year ? <span className="hol-row-meta">{String(pick.year)}</span> : null}
                    {role ? <span className={`hol-chip hol-chip--${chip}`}>{role}</span> : null}
                  </span>
                  <span className="hol-row-note">{String(pick.curator_note || pick.note || "")}</span>
                  {pick.matched_because ? (
                    <span className="hol-row-why">Why it matched: {String(pick.matched_because)}</span>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ol>
      ) : titles.length ? (
        <ol className="hol-rows" data-testid={`live-shelf-titles-${item.id}`}>
          {titles.map((row, index) => {
            const id = Number(row.id);
            const saved = String(row.curator_note || row.why || "").trim();
            const role = shelfPickRole(row.shelf_role || row.role);
            const chip = shelfRoleChip(role);
            const label = role || shelfRoleLabel(row.rail_role, { hasNote: Boolean(saved) });
            const meta = [row.year, firstGenre(row.genres)].filter(Boolean).join(" · ");
            return (
              <li
                key={row.id}
                className={`hol-row${dragIndex === index ? " is-dragging" : ""}`}
                data-testid={`live-shelf-title-${item.id}-${row.id}`}
                onDragOver={(event) => event.preventDefault()}
                onDrop={() => {
                  if (dragIndex == null || dragIndex === index) return;
                  const next = [...ids];
                  const [moved] = next.splice(dragIndex, 1);
                  next.splice(index, 0, moved);
                  setDragIndex(null);
                  void saveOrder(next);
                }}
              >
                <button
                  type="button"
                  className="hol-row-handle"
                  draggable={!busy}
                  disabled={busy}
                  aria-label={`Move ${row.title || "title"}: drag, or use the up and down arrows`}
                  data-testid={`live-shelf-drag-${item.id}-${row.id}`}
                  onDragStart={() => setDragIndex(index)}
                  onDragEnd={() => setDragIndex(null)}
                  onKeyDown={(event) => onHandleKey(event, index)}
                />
                <Poster
                  className="hol-row-poster"
                  src={row.poster_url || null}
                  title={row.title || ""}
                  year={row.year ?? null}
                  itemId={row.id}
                />
                <span className="hol-row-body">
                  <span className="hol-row-head">
                    <b className="hol-row-title">{row.title}</b>
                    {meta ? <span className="hol-row-meta">{meta}</span> : null}
                    <span className={`hol-chip${chip ? ` hol-chip--${chip}` : ""}`}>{label}</span>
                  </span>
                  {editing === id ? (
                    <span className="hol-row-edit">
                      <label className="sr-only" htmlFor={`hol-note-${item.id}-${id}`}>
                        Curator note for {row.title}
                      </label>
                      <textarea
                        id={`hol-note-${item.id}-${id}`}
                        rows={2}
                        value={draft}
                        autoFocus
                        placeholder="Why this title, for this household, this year"
                        data-testid={`live-shelf-note-${item.id}-${row.id}`}
                        disabled={busy}
                        onChange={(event) => setDraft(event.target.value)}
                      />
                      <span className="hol-row-edit-actions">
                        <button
                          type="button"
                          className="primary"
                          disabled={busy}
                          data-testid={`live-shelf-note-save-${item.id}-${row.id}`}
                          onClick={() =>
                            void run(async () => {
                              const result = (await setHolidayRailCuratorNote(
                                item.id,
                                id,
                                draft.trim(),
                              )) as { preview?: ShelfRail };
                              if (result?.preview) setRail(result.preview);
                              else await loadRail();
                              setEditing(null);
                            }, "Note saved.")
                          }
                        >
                          Save note
                        </button>
                        <button type="button" className="ghost" disabled={busy} onClick={() => setEditing(null)}>
                          Cancel
                        </button>
                      </span>
                    </span>
                  ) : saved ? (
                    <span className="hol-row-note">{saved}</span>
                  ) : (
                    <span className="hol-row-note hol-row-note--empty">No note yet.</span>
                  )}
                  {row.matched_because ? (
                    <span className="hol-row-why">Why it matched: {row.matched_because}</span>
                  ) : null}
                </span>
                <span className="hol-row-actions">
                  <button
                    type="button"
                    className="hol-row-button"
                    disabled={busy || editing === id}
                    data-testid={`live-shelf-edit-${item.id}-${row.id}`}
                    onClick={() => {
                      setEditing(id);
                      setDraft(saved);
                    }}
                  >
                    Edit note
                  </button>
                  <button
                    type="button"
                    className="hol-row-button"
                    disabled={busy}
                    data-testid={`live-shelf-remove-${item.id}-${row.id}`}
                    onClick={() =>
                      run(async () => {
                        await setHolidayRailTitle(item.id, {
                          library_item_id: id,
                          curation: "exclude",
                        });
                        if (editing === id) setEditing(null);
                        await loadRail();
                      }, `${row.title} is off this shelf.`)
                    }
                  >
                    Not a fit
                  </button>
                </span>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="hol-empty" data-testid={`live-shelf-empty-${item.id}`}>
          {rail?.note ||
            "Nothing in your library matches this holiday yet. Widen the words under Matching, or add a title."}
        </p>
      )}

      {adding ? (
        <div className="hol-add">
          <form
            className="hol-add-form"
            onSubmit={async (event) => {
              event.preventDefault();
              if (!query.trim()) return;
              await run(async () => {
                const result = (await searchHolidayLibrary(query.trim(), { limit: 8 })) as {
                  items?: LibraryHit[];
                };
                setHits(result?.items || []);
              });
            }}
          >
            <label className="sr-only" htmlFor={`hol-search-${item.id}`}>
              Search your library
            </label>
            <input
              id={`hol-search-${item.id}`}
              type="search"
              value={query}
              autoFocus
              placeholder="Search your library"
              data-testid={`live-shelf-search-${item.id}`}
              onChange={(event) => setQuery(event.target.value)}
            />
            <button type="submit" className="ghost" disabled={busy || !query.trim()}>
              Search
            </button>
            <button
              type="button"
              className="ghost"
              onClick={() => {
                setAdding(false);
                setHits(null);
                setQuery("");
              }}
            >
              Done
            </button>
          </form>
          {hits ? (
            <ul className="hol-hits">
              {hits.length === 0 ? <li className="hol-empty">No matches in your library.</li> : null}
              {hits.map((hit) => (
                <li key={hit.id}>
                  <span>
                    {hit.title}
                    {hit.year ? ` (${hit.year})` : ""}
                  </span>
                  <button
                    type="button"
                    className="hol-row-button"
                    disabled={busy}
                    data-testid={`live-shelf-add-${item.id}-${hit.id}`}
                    onClick={() =>
                      saveOrder(addShelfIdFirst(ids, hit.id)).then(() => {
                        setHits(null);
                        setQuery("");
                      })
                    }
                  >
                    Add to the front
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : (
        <button
          type="button"
          className="hol-link"
          data-testid={`live-shelf-add-open-${item.id}`}
          onClick={() => setAdding(true)}
        >
          + Add a title from the library
        </button>
      )}
    </div>
  );
}

/** Live keeps channel settings. Holiday shelves live on Holidays & seasons. */
export default function SeasonalShelves() {
  return (
    <section className="live-studio-card live-shelves" data-testid="live-holiday-shelves-link">
      <header className="live-studio-card-head">
        <div>
          <h3>Holiday shelves</h3>
          <p className="live-studio-hint">
            Themes, picks, dates, and Live blocks for the seasons on Explore are on one page.
          </p>
        </div>
      </header>
      <p className="live-studio-hint">
        <Link to="/admin/holidays" className="btn-link" data-testid="live-open-holidays">
          Holidays & seasons
        </Link>
      </p>
    </section>
  );
}
