import { useEffect, useMemo, useRef, useState } from "react";
import { getLiveChannelsCraftOptions } from "../../../api/client";
import {
  probeStudioSource,
  studioPickerShows,
  type StudioChannelDetail,
  type StudioPickerShow,
  type StudioProbe,
  type StudioSourceInput,
  type StudioSourcePatch,
} from "../../../api/liveStudio";
import { hoursLabel } from "../../../lib/liveStudio";

type TabId = "lists" | "shows" | "collections" | "filter" | "recent" | "curator";

const TABS: { id: TabId; label: string; icon?: string }[] = [
  { id: "lists", label: "Lists" },
  { id: "shows", label: "Shows" },
  { id: "collections", label: "Collections" },
  { id: "filter", label: "Movies by filter" },
  { id: "recent", label: "Recently added" },
  { id: "curator", label: "Ask the curator", icon: "auto_awesome" },
];

const LIST_GROUPS: [string, string][] = [
  ["mine", "Your lists"],
  ["course", "Courses"],
  ["shared", "Shared with you"],
  ["curator", "From curators"],
  ["published", "Published by the household"],
];

const RECENT_SIZES = [20, 60, 120, 200];
const PROBE_MS = 350;

type CraftRow = {
  id: string;
  title: string;
  item_count: number;
  source: string;
  group?: string;
  owner_name?: string;
  media_types?: { movie?: number; show?: number };
};

type FilterOption = { value: string | number; label: string; count?: number };

type CraftOptions = {
  collections?: CraftRow[];
  filter_options?: {
    genres?: FilterOption[];
    decades?: FilterOption[];
    content_ratings?: FilterOption[];
  };
};

type ShowPick = { from?: number; to?: number };

function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

function listMeta(row: CraftRow): string {
  const group = LIST_GROUPS.find(([id]) => id === row.group)?.[1];
  const bits = [group, plural(Number(row.item_count || 0), "title")];
  if (row.owner_name && row.group !== "mine") bits.push(row.owner_name);
  return bits.filter(Boolean).join(" · ");
}

function useProbe(channelId: string, source: StudioSourceInput | null) {
  const [probe, setProbe] = useState<StudioProbe | null>(null);
  const [busy, setBusy] = useState(false);
  const key = source ? JSON.stringify(source) : "";
  useEffect(() => {
    if (!key) {
      setProbe(null);
      return undefined;
    }
    const controller = new AbortController();
    setBusy(true);
    const timer = window.setTimeout(() => {
      probeStudioSource(channelId, JSON.parse(key) as StudioSourceInput, controller.signal)
        .then((result) => setProbe(result))
        .catch(() => setProbe(null))
        .finally(() => setBusy(false));
    }, PROBE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [channelId, key]);
  return { probe, busy };
}

/**
 * Add source (design/boards/live-studio/pool.html, picker): one picker, a tab per kind of source.
 * Lists shows every list the owner can see, grouped. Shows are multi-select with a season range
 * each; a show already in the pool is marked and edits its range.
 */
export default function AddSourcePicker({
  channel,
  onClose,
  onAdd,
}: {
  channel: StudioChannelDetail;
  onClose: () => void;
  onAdd: (items: StudioSourceInput[], edits?: { id: string; patch: StudioSourcePatch }[]) => void;
}) {
  const [tab, setTab] = useState<TabId>("lists");
  const [options, setOptions] = useState<CraftOptions | null>(null);
  const [optionsError, setOptionsError] = useState(false);
  const [pickedLists, setPickedLists] = useState<Set<string>>(new Set());
  const [pickedCollections, setPickedCollections] = useState<Set<string>>(new Set());
  const [shows, setShows] = useState<StudioPickerShow[] | null>(null);
  const [showGenres, setShowGenres] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [genre, setGenre] = useState("");
  const [pickedShows, setPickedShows] = useState<Map<string, ShowPick>>(new Map());
  const [combined, setCombined] = useState(false);
  const [genres, setGenres] = useState<string[]>([]);
  const [decade, setDecade] = useState<number | null>(null);
  const [ratings, setRatings] = useState<string[]>([]);
  const [recent, setRecent] = useState(60);
  const [sentence, setSentence] = useState("");
  const dialog = useRef<HTMLDivElement>(null);

  const inPool = useMemo(() => {
    const map = new Map<string, { id: string; from?: number; to?: number }>();
    for (const s of channel.sources) {
      map.set(`${s.kind}:${s.ref}`, {
        id: s.id,
        from: s.rules?.season_from,
        to: s.rules?.season_to,
      });
    }
    return map;
  }, [channel.sources]);

  useEffect(() => {
    let live = true;
    getLiveChannelsCraftOptions()
      .then((result: unknown) => live && setOptions(result as CraftOptions))
      .catch(() => live && setOptionsError(true));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      studioPickerShows({ q: query.trim(), genre }, controller.signal)
        .then((result) => {
          setShows(result.shows);
          setShowGenres((prev) => (prev.length ? prev : result.genres));
        })
        .catch(() => undefined);
    }, PROBE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [query, genre]);

  useEffect(() => {
    dialog.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  // Shows already in the pool start ticked, with their range.
  useEffect(() => {
    setPickedShows((prev) => {
      const next = new Map(prev);
      for (const s of channel.sources) {
        if (s.kind === "show" && !next.has(s.ref))
          next.set(s.ref, { from: s.rules?.season_from, to: s.rules?.season_to });
      }
      return next;
    });
  }, [channel.sources]);

  const rows = options?.collections || [];
  const listRows = rows.filter((r) => r.source !== "plex");
  const plexRows = rows.filter((r) => r.source === "plex");

  const filterSource: StudioSourceInput | null =
    tab === "filter"
      ? {
          kind: "filter",
          media_scope: "movies",
          filters: {
            ...(genres.length ? { genres } : {}),
            ...(decade ? { decade } : {}),
            ...(ratings.length ? { content_ratings: ratings } : {}),
          },
          order: "shuffle",
        }
      : tab === "recent"
        ? { kind: "recently_added", limit: recent, order: "newest_first" }
        : tab === "curator" && sentence.trim().length >= 3
          ? { kind: "filter", motif: sentence.trim(), media_scope: "both", order: "shuffle" }
          : null;
  const { probe, busy: probing } = useProbe(channel.id, filterSource);

  function toggle(set: Set<string>, id: string, apply: (next: Set<string>) => void) {
    const next = new Set(set);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    apply(next);
  }

  function filterLabel(): string {
    const bits = [
      genres.join(" & "),
      decade ? `${decade}s` : "",
      ratings.length ? `rated ${ratings.join(", ")}` : "",
    ];
    return bits.filter(Boolean).join(" · ") || "Every movie";
  }

  // ── What Add does, per tab ──
  const newShows = [...pickedShows.entries()].filter(([key]) => !inPool.has(`show:${key}`));
  const rangeEdits: { id: string; patch: StudioSourcePatch }[] = [];
  for (const [key, pick] of pickedShows.entries()) {
    const existing = inPool.get(`show:${key}`);
    if (!existing) continue;
    if (
      (existing.from ?? null) === (pick.from ?? null) &&
      (existing.to ?? null) === (pick.to ?? null)
    )
      continue;
    rangeEdits.push({
      id: existing.id,
      patch: { rules: { season_from: pick.from ?? null, season_to: pick.to ?? null } },
    });
  }
  const showByKey = new Map((shows || []).map((s) => [s.rating_key, s]));

  let summary = "";
  let addLabel = "Add";
  let canAdd = false;
  if (tab === "lists" || tab === "collections") {
    const set = tab === "lists" ? pickedLists : pickedCollections;
    const picked = (tab === "lists" ? listRows : plexRows).filter((r) => set.has(r.id));
    const titles = picked.reduce((n, r) => n + Number(r.item_count || 0), 0);
    summary = picked.length
      ? `${plural(picked.length, tab === "lists" ? "list" : "collection")} · ${plural(titles, "title")}`
      : "";
    addLabel = picked.length
      ? `Add ${plural(picked.length, tab === "lists" ? "list" : "collection")}`
      : "Add";
    canAdd = picked.length > 0;
  } else if (tab === "shows") {
    const known = newShows.map(([key]) => showByKey.get(key)).filter(Boolean) as StudioPickerShow[];
    const episodes = known.reduce((n, s) => n + s.episode_count, 0);
    const minutes = known.reduce((n, s) => n + s.minutes, 0);
    summary = newShows.length
      ? `${plural(newShows.length, "show")} · ${plural(episodes, "episode")} · ${hoursLabel(minutes)}`
      : "";
    addLabel = newShows.length
      ? `Add ${plural(newShows.length, "show")}`
      : rangeEdits.length
        ? "Save seasons"
        : "Add";
    canAdd = newShows.length > 0 || rangeEdits.length > 0;
  } else if (filterSource) {
    summary = probe
      ? `${plural(probe.match_count, "match", "matches")} · ${hoursLabel(probe.match_minutes)}`
      : probing
        ? "Counting…"
        : "";
    canAdd = Boolean(probe && probe.match_count > 0);
  }

  function add() {
    if (tab === "lists" || tab === "collections") {
      const set = tab === "lists" ? pickedLists : pickedCollections;
      const kind = tab === "lists" ? "list" : "collection";
      const picked = (tab === "lists" ? listRows : plexRows).filter((r) => set.has(r.id));
      onAdd(picked.map((r) => ({ kind, ref: r.id, label: r.title })));
      return;
    }
    if (tab === "shows") {
      if (combined && newShows.length > 1) {
        const keys = newShows.map(([key]) => key);
        const names = keys.map((k) => showByKey.get(k)?.title).filter(Boolean);
        onAdd(
          [
            {
              kind: "items",
              rating_keys: keys,
              label: names.length <= 3 ? names.join(", ") : `${names.length} shows`,
              order: "rotate",
            },
          ],
          rangeEdits,
        );
        return;
      }
      onAdd(
        newShows.map(([key, pick]) => ({
          kind: "show" as const,
          ref: key,
          label: showByKey.get(key)?.title || "Show",
          order: "in_order" as const,
          ...(pick.from != null ? { season_from: pick.from } : {}),
          ...(pick.to != null ? { season_to: pick.to } : {}),
        })),
        rangeEdits,
      );
      return;
    }
    if (!filterSource) return;
    if (tab === "filter") onAdd([{ ...filterSource, label: filterLabel() }]);
    else if (tab === "recent") onAdd([{ ...filterSource, label: "Recently added" }]);
    else onAdd([{ ...filterSource, label: sentence.trim().slice(0, 120) }]);
  }

  function renderRows(
    list: CraftRow[],
    set: Set<string>,
    kind: string,
    apply: (next: Set<string>) => void,
  ) {
    return list.map((row) => {
      const taken = inPool.has(`${kind}:${row.id}`);
      const on = taken || set.has(row.id);
      return (
        <label
          key={`${kind}-${row.id}`}
          className={`lsa-row${on ? " is-on" : ""}`}
          data-testid={`lsa-${kind}-${row.id}`}
        >
          <input
            type="checkbox"
            checked={on}
            disabled={taken}
            onChange={() => toggle(set, row.id, apply)}
          />
          <span className="lsa-row-copy">
            <span className="lsa-row-t">{row.title}</span>
            <span className="lst-mut">
              {kind === "list" ? listMeta(row) : plural(Number(row.item_count || 0), "title")}
            </span>
          </span>
          {taken ? <span className="kit-pill kit-pill--mut">In pool</span> : null}
        </label>
      );
    });
  }

  function body() {
    if (tab === "lists" || tab === "collections") {
      if (optionsError)
        return <p className="lsa-empty">Couldn’t load your lists. Close and try again.</p>;
      if (!options) return <p className="lsa-empty">Loading…</p>;
      if (tab === "collections") {
        if (!plexRows.length) return <p className="lsa-empty">No Plex collections found.</p>;
        return renderRows(plexRows, pickedCollections, "collection", setPickedCollections);
      }
      if (!listRows.length)
        return <p className="lsa-empty">No lists yet. Make one in Lists, then add it here.</p>;
      return LIST_GROUPS.map(([id, label]) => {
        const group = listRows.filter((r) => (r.group || "published") === id);
        if (!group.length) return null;
        return (
          <div key={id} role="group" aria-label={label}>
            <div className="lsa-group">{label}</div>
            {renderRows(group, pickedLists, "list", setPickedLists)}
          </div>
        );
      });
    }
    if (tab === "shows") {
      return (
        <>
          <div className="lsa-search">
            <label className="lst-inp lsa-search-inp">
              <span className="material-symbols-outlined" aria-hidden="true">
                search
              </span>
              <input
                type="search"
                value={query}
                placeholder="Search shows"
                aria-label="Search shows"
                data-testid="lsa-show-search"
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            {showGenres.slice(0, 6).map((g) => (
              <button
                key={g}
                type="button"
                className={`lsp-chip lsa-chip${genre === g ? " is-on" : ""}`}
                aria-pressed={genre === g}
                onClick={() => setGenre(genre === g ? "" : g)}
              >
                {g}
              </button>
            ))}
          </div>
          {shows == null ? <p className="lsa-empty">Loading…</p> : null}
          {shows && !shows.length ? <p className="lsa-empty">No shows match.</p> : null}
          {(shows || []).map((show) => {
            const pick = pickedShows.get(show.rating_key);
            const taken = inPool.has(`show:${show.rating_key}`);
            const on = Boolean(pick);
            const seasons = show.seasons.length ? show.seasons : [1];
            const setPick = (next: ShowPick | null) =>
              setPickedShows((prev) => {
                const map = new Map(prev);
                if (next) map.set(show.rating_key, next);
                else map.delete(show.rating_key);
                return map;
              });
            return (
              <div
                key={show.rating_key}
                className={`lsa-row lsa-show${on ? " is-on" : ""}`}
                data-testid={`lsa-show-${show.rating_key}`}
              >
                <input
                  type="checkbox"
                  checked={on}
                  disabled={taken}
                  aria-label={show.title}
                  onChange={(e) => setPick(e.target.checked ? {} : null)}
                />
                <span className="lsa-poster" aria-hidden="true" />
                <span className="lsa-row-copy">
                  <span className="lsa-row-t">{show.title}</span>
                  <span className="lst-mut">
                    {plural(show.season_count, "season")} · {plural(show.episode_count, "episode")}
                  </span>
                </span>
                {taken ? <span className="kit-pill kit-pill--mut">In pool</span> : null}
                <span className="lst-mut3 lsa-seasons-l">Seasons</span>
                <span className={`lsa-seasons${on ? "" : " is-dim"}`}>
                  <select
                    aria-label={`${show.title}: first season`}
                    disabled={!on}
                    value={pick?.from ?? ""}
                    data-testid={`lsa-from-${show.rating_key}`}
                    onChange={(e) =>
                      setPick({
                        ...pick,
                        from: e.target.value ? Number(e.target.value) : undefined,
                      })
                    }
                  >
                    <option value="">All</option>
                    {seasons.map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                  <span aria-hidden="true">–</span>
                  <select
                    aria-label={`${show.title}: last season`}
                    disabled={!on || pick?.from == null}
                    value={pick?.to ?? ""}
                    data-testid={`lsa-to-${show.rating_key}`}
                    onChange={(e) =>
                      setPick({ ...pick, to: e.target.value ? Number(e.target.value) : undefined })
                    }
                  >
                    <option value="">{pick?.from == null ? "" : "End"}</option>
                    {seasons
                      .filter((n) => pick?.from == null || n >= pick.from)
                      .map((n) => (
                        <option key={n} value={n}>
                          {n}
                        </option>
                      ))}
                  </select>
                </span>
              </div>
            );
          })}
        </>
      );
    }
    if (tab === "filter") {
      const f = options?.filter_options || {};
      const chipRow = (
        label: string,
        items: FilterOption[] | undefined,
        isOn: (v: FilterOption) => boolean,
        flip: (v: FilterOption) => void,
      ) =>
        items?.length ? (
          <div className="lsa-filter" role="group" aria-label={label}>
            <div className="lst-eyebrow">{label}</div>
            <div className="lsa-chips">
              {items.slice(0, 18).map((item) => (
                <button
                  key={String(item.value)}
                  type="button"
                  className={`lsp-chip lsa-chip${isOn(item) ? " is-on" : ""}`}
                  aria-pressed={isOn(item)}
                  onClick={() => flip(item)}
                >
                  {item.label || String(item.value)}
                </button>
              ))}
            </div>
          </div>
        ) : null;
      return (
        <div className="lsa-pad">
          {!options ? <p className="lsa-empty">Loading…</p> : null}
          {chipRow(
            "Genre",
            f.genres,
            (g) => genres.includes(String(g.value)),
            (g) =>
              setGenres((prev) =>
                prev.includes(String(g.value))
                  ? prev.filter((x) => x !== String(g.value))
                  : [...prev, String(g.value)],
              ),
          )}
          {chipRow(
            "Decade",
            f.decades,
            (d) => decade === Number(d.value),
            (d) => setDecade(decade === Number(d.value) ? null : Number(d.value)),
          )}
          {chipRow(
            "Rating",
            f.content_ratings,
            (r) => ratings.includes(String(r.value)),
            (r) =>
              setRatings((prev) =>
                prev.includes(String(r.value))
                  ? prev.filter((x) => x !== String(r.value))
                  : [...prev, String(r.value)],
              ),
          )}
          <ProbeSample probe={probe} />
        </div>
      );
    }
    if (tab === "recent") {
      return (
        <div className="lsa-pad">
          <div className="lst-eyebrow">The newest movies added to the library</div>
          <div className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="How many">
            {RECENT_SIZES.map((n) => (
              <button
                key={n}
                type="button"
                role="radio"
                aria-checked={recent === n}
                className={recent === n ? "is-on" : ""}
                onClick={() => setRecent(n)}
              >
                {n}
              </button>
            ))}
          </div>
          <p className="lst-mut">
            Newest first. It refreshes with every rebuild, so arrivals join on their own.
          </p>
          <ProbeSample probe={probe} />
        </div>
      );
    }
    return (
      <div className="lsa-pad">
        <label className="lst-eyebrow" htmlFor="lsa-sentence">
          Say what this source should play
        </label>
        <textarea
          id="lsa-sentence"
          className="lst-inp lsa-sentence"
          rows={3}
          maxLength={120}
          value={sentence}
          placeholder="Rainy-night detective stories"
          data-testid="lsa-sentence"
          onChange={(e) => setSentence(e.target.value)}
        />
        <p className="lst-mut">
          The pick matches your words against titles, genres and summaries in the library, and
          updates as you type. It refreshes with every rebuild.
        </p>
        <ProbeSample probe={probe} />
      </div>
    );
  }

  return (
    <div
      className="lsa-scrim"
      role="presentation"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        className="lsa"
        role="dialog"
        aria-modal="true"
        aria-labelledby="lsa-title"
        tabIndex={-1}
        ref={dialog}
        data-testid="lsa"
      >
        <div className="lsa-head">
          <div>
            <div className="lst-eyebrow">{channel.name}</div>
            <h2 id="lsa-title" className="lsa-title">
              Add source
            </h2>
          </div>
          <button
            type="button"
            className="lsb-ibtn"
            aria-label="Close"
            data-testid="lsa-close"
            onClick={onClose}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>
        <div className="lst-tabs lsa-tabs" role="tablist" aria-label="Kind of source">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              className={`lst-tab${tab === t.id ? " is-on" : ""}${t.icon ? " lsa-tab-ink" : ""}`}
              data-testid={`lsa-tab-${t.id}`}
              onClick={() => setTab(t.id)}
            >
              {t.icon ? (
                <span className="material-symbols-outlined" aria-hidden="true">
                  {t.icon}
                </span>
              ) : null}
              {t.label}
            </button>
          ))}
        </div>
        <div className="lsa-body" role="tabpanel">
          {body()}
        </div>
        <div className="lsa-foot">
          <span className="lsa-summary" data-testid="lsa-summary">
            {summary}
          </span>
          {tab === "shows" && newShows.length > 1 ? (
            <span className="lsa-mode">
              <span className="lst-mut">Added as</span>
              <span className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="Added as">
                <button
                  type="button"
                  role="radio"
                  aria-checked={!combined}
                  className={!combined ? "is-on" : ""}
                  onClick={() => setCombined(false)}
                >
                  One source each
                </button>
                <button
                  type="button"
                  role="radio"
                  aria-checked={combined}
                  className={combined ? "is-on" : ""}
                  data-testid="lsa-combined"
                  onClick={() => setCombined(true)}
                >
                  One combined source
                </button>
              </span>
            </span>
          ) : null}
          <span className="lsa-foot-end">
            <button type="button" className="btn btn-ghost btn-md" onClick={onClose}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary btn-md"
              disabled={!canAdd}
              data-testid="lsa-add"
              onClick={add}
            >
              {addLabel}
            </button>
          </span>
        </div>
        {tab === "shows" && combined && newShows.length > 1 ? (
          <p className="lsa-note lst-mut">
            One combined source rotates the shows and plays every season; set ranges by adding each
            show on its own.
          </p>
        ) : null}
      </div>
    </div>
  );
}

function ProbeSample({ probe }: { probe: StudioProbe | null }) {
  if (!probe || !probe.sample.length) return null;
  return (
    <div className="lsa-sample" data-testid="lsa-sample">
      <div className="lst-eyebrow">For example</div>
      <ul>
        {probe.sample.map((s, i) => (
          <li key={`${s.title}-${i}`}>
            {s.show_title ? `${s.show_title} · ${s.title}` : s.title}
            {s.year ? <span className="lst-mut"> · {s.year}</span> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
