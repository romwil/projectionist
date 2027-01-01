import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import type { Features, LibraryItem } from "../api/types";
import {
  confirmAction,
  getFeatures,
  getPerson,
  getPersonBeyond,
  proposeAction,
} from "../api/client";
import BackLink from "../components/BackLink";
import { EmptyState, PartError, Skeleton } from "../components/states";
import { useCuratorPageContext } from "../components/CuratorPanelProvider";
import PosterArt from "../components/PosterArt";
import RequestRulesHint from "../components/RequestRulesHint";
import TitleDetailLink from "../components/TitleDetailLink";
import CuratorWhyCard from "../components/title/CuratorWhyCard";
import { useAuthGate } from "../components/UserMenu";
import { useRequestRules } from "../hooks/useRequestRules";
import AppShell from "../layouts/AppShell";
import {
  alreadyInArrMessage,
  buildProposeActionBody,
  isAddableToRadarr,
  isAddableToSonarr,
  isAlreadyInArr,
  isRequestableInSeerr,
  requestPathFromFeatures,
  resolveAddCapability,
  serviceLabelForTarget,
} from "../lib/addActions";
import { loadAuthSnapshot } from "../lib/authGate";
import { titleIsHeld, waitingLabel } from "../lib/requestRules";
import { ROUTES } from "../lib/backNav.js";
import {
  BEYOND_STATUS,
  beyondItemShowsAcquire,
  beyondStatusForError,
  beyondStatusForResult,
  isBeyondItemAcquirable,
} from "../lib/beyondSearch";
import {
  BEYOND_PREVIEW,
  beyondHeadline,
  personCardRole,
  personDepartments,
  personFacts,
  personGridItems,
  personRoleTabs,
  personStats,
  pickRandom,
  playableUnwatched,
} from "../lib/personPageNew";
import { libraryWatchTo } from "../lib/theaterPlayer";
import { followLateFacts } from "../lib/lateFacts";

const EMPTY_LIBRARY_COPY =
  "Their biography is here, but nothing in your shelves is credited to them yet.";

type BeyondState = { status: string; items: LibraryItem[]; total: number };
type CardAction =
  { state: "busy" } | { state: "done"; label: string } | { state: "error"; message: string };

function initials(name: string) {
  const parts = String(name || "")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const letters = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : parts;
  return letters.map((p) => p[0]?.toUpperCase() || "").join("") || "?";
}

function pickTarget(
  item: LibraryItem,
  capability: ReturnType<typeof resolveAddCapability>,
): "seerr" | "radarr" | "sonarr" | null {
  if (capability.canRequest && isRequestableInSeerr(item)) return "seerr";
  if (capability.canAdd && isAddableToRadarr(item)) return "radarr";
  if (capability.canAdd && isAddableToSonarr(item)) return "sonarr";
  return null;
}

function beyondKey(item: LibraryItem, idx: number) {
  return `${item.media_type || "movie"}-${item.tmdb_id || item.title || idx}`;
}

export default function PersonPage() {
  const { personRef } = useParams();
  return <PersonPageContent key={String(personRef ?? "")} />;
}

function PersonPageContent() {
  const { personRef } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const auth = useAuthGate();
  const [person, setPerson] = useState<any | null>(null);
  const [error, setError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [bioOpen, setBioOpen] = useState(false);
  const [role, setRole] = useState("all");
  const [features, setFeatures] = useState<Features | null>(null);
  const [autoconfirmAdds, setAutoconfirmAdds] = useState(false);
  const [beyond, setBeyond] = useState<BeyondState>({
    status: BEYOND_STATUS.idle,
    items: [],
    total: 0,
  });
  const [showAllBeyond, setShowAllBeyond] = useState(false);
  const [cardActions, setCardActions] = useState<Record<string, CardAction>>({});
  const [notice, setNotice] = useState("");
  const beyondReq = useRef(0);

  useCuratorPageContext(
    person?.name && personRef
      ? {
          type: "person",
          id: String(personRef),
          title: String(person.name),
        }
      : null,
  );

  // The parent keys this page by person, so state starts fresh for each one.
  useEffect(() => {
    let active = true;
    let stopFollowing = () => {};
    setError("");
    getPerson(personRef)
      .then((payload) => {
        if (!active) return;
        setPerson(payload);
        stopFollowing = followLateFacts(payload, () => getPerson(personRef), setPerson);
      })
      .catch((err) => {
        if (active) setError((err as { message?: string }).message || "Could not load person.");
      });
    return () => {
      active = false;
      stopFollowing();
    };
  }, [personRef, loadAttempt]);

  useEffect(() => {
    let active = true;
    getFeatures()
      .then((f) => active && setFeatures(f))
      .catch(() => {});
    loadAuthSnapshot()
      .then((snap: { user?: { autoconfirm_adds?: boolean } | null }) => {
        if (active) setAutoconfirmAdds(Boolean(snap?.user?.autoconfirm_adds));
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const titles = useMemo(() => (Array.isArray(person?.titles) ? person.titles : []), [person]);
  const tabs = useMemo(() => personRoleTabs(titles), [titles]);
  const grid = useMemo(() => personGridItems(titles, role), [titles, role]);
  const stats = useMemo(() => (person ? personStats(person) : []), [person]);
  const playable = useMemo(() => playableUnwatched(titles), [titles]);

  const capability = resolveAddCapability({
    role: String(auth.role || "member"),
    requestPath: requestPathFromFeatures(features),
    multiUserEnabled: Boolean(features?.multi_user_enabled ?? auth.multiUserEnabled),
    isYouth: Boolean(auth.isYouth),
    autoconfirmAdds,
  });
  const requestRules = useRequestRules(Boolean(capability.canRequest && auth.role !== "owner"));

  const shell = (children: React.ReactNode) => (
    <AppShell
      className="pp-page"
      testId="person-page"
      variant="topbar"
      leading={<BackLink fallbackTo={ROUTES.explore} />}
    >
      {children}
    </AppShell>
  );

  const isOwner = String(auth.role || "") === "owner";
  if (error) {
    return shell(
      <PartError
        cause={error}
        isOwner={isOwner}
        onRetry={() => setLoadAttempt((n) => n + 1)}
        testId="person-error"
      />,
    );
  }
  if (!person) {
    return shell(
      <div className="pp-state" data-testid="person-loading">
        <Skeleton kind="hero" testId="person-loading-hero" label="Loading this person" />
        <Skeleton kind="line" count={3} testId="person-loading-lines" label="Loading this person" />
      </div>,
    );
  }

  const name = String(person.name || "Unknown");
  const bio = String(person.biography || "").trim();
  const facts = personFacts(person);
  const departments = personDepartments(person) || "In your library";
  const beyondCount = typeof person.beyond_count === "number" ? person.beyond_count : null;
  const showBeyondCard = beyondCount !== null && beyondCount > 0;
  const startWith = person.start_with;

  async function runBeyond() {
    if (beyond.status === BEYOND_STATUS.loading) return;
    beyondReq.current += 1;
    const req = beyondReq.current;
    setBeyond({ status: BEYOND_STATUS.loading, items: [], total: 0 });
    try {
      const payload = await getPersonBeyond(personRef);
      if (beyondReq.current !== req) return;
      const items = Array.isArray(payload?.items) ? payload.items : [];
      setBeyond({
        status: beyondStatusForResult(payload),
        items,
        total: Number(payload?.total) || items.length,
      });
    } catch (err) {
      if (beyondReq.current !== req) return;
      setBeyond({ status: beyondStatusForError(err), items: [], total: 0 });
    }
  }

  async function acquire(item: LibraryItem, key: string) {
    const target = pickTarget(item, capability);
    if (!target) return;
    const label = item.title || "this title";
    const service = serviceLabelForTarget(target);
    setCardActions((prev) => ({ ...prev, [key]: { state: "busy" } }));
    setNotice("");
    try {
      const proposal = await proposeAction(buildProposeActionBody(item, target));
      const result = isAlreadyInArr(proposal)
        ? proposal
        : await confirmAction(proposal.confirmation_token);
      if (isAlreadyInArr(result)) setNotice(alreadyInArrMessage(result, { label, service }));
      else if (target === "seerr") {
        const { seerrConfirmCopy } = await import("../lib/requestRules");
        const copy = seerrConfirmCopy(result, label);
        setNotice(copy.notice);
        setCardActions((prev) => ({ ...prev, [key]: { state: "done", label: copy.label } }));
        return;
      } else setNotice(`Added “${label}” to ${service}.`);
      setCardActions((prev) => ({ ...prev, [key]: { state: "done", label: "In queue" } }));
    } catch (err) {
      const message = (err as { message?: string })?.message || "Could not add this title.";
      setCardActions((prev) => ({ ...prev, [key]: { state: "error", message } }));
    }
  }

  function playSomething() {
    const pick = pickRandom(playable);
    if (!pick?.rating_key) return;
    navigate(libraryWatchTo(String(pick.rating_key), location) as any);
  }

  async function share() {
    const url = typeof window !== "undefined" ? window.location.href : "";
    try {
      if (typeof navigator !== "undefined" && navigator.share) {
        await navigator.share({ title: name, url });
        return;
      }
      await navigator.clipboard.writeText(url);
      setNotice("Link copied.");
    } catch {
      /* the person closed the share sheet */
    }
  }

  const beyondItems = showAllBeyond ? beyond.items : beyond.items.slice(0, BEYOND_PREVIEW);
  const beyondShown = beyond.status === BEYOND_STATUS.loaded;

  return shell(
    <div className="pp-root" data-testid="pp-root">
      <section className="pp-head" data-testid="person-hero">
        <div className="pp-face">
          {person.profile_url ? (
            <img src={person.profile_url} alt="" className="pp-face-img" />
          ) : (
            <span className="pp-face-initials" aria-hidden="true">
              {initials(name)}
            </span>
          )}
        </div>

        <div className="pp-identity">
          <p className="pp-eyebrow" data-testid="person-departments">
            {departments}
          </p>
          <h1 className="pp-name" data-testid="person-name" title={name}>
            {name}
          </h1>
          {facts.length ? (
            <p className="pp-facts" data-testid="person-facts">
              {facts.map((fact, idx) => (
                <span key={fact}>
                  {idx ? (
                    <span className="pp-sep" aria-hidden="true">
                      ·
                    </span>
                  ) : null}
                  {fact}
                </span>
              ))}
            </p>
          ) : null}
          {bio ? (
            <div className="pp-bio" data-testid="person-bio">
              <p className={`pp-bio-text${bioOpen ? " is-open" : ""}`}>{bio}</p>
              {bio.length > 280 ? (
                <button
                  type="button"
                  className="pp-bio-more"
                  aria-expanded={bioOpen}
                  data-testid="person-bio-toggle"
                  onClick={() => setBioOpen((open) => !open)}
                >
                  {bioOpen ? "Less" : "More"}
                </button>
              ) : null}
              {person.biography_url ? (
                <a
                  className="pp-bio-more pp-bio-source"
                  href={String(person.biography_url)}
                  target="_blank"
                  rel="noreferrer"
                  data-testid="person-bio-source"
                >
                  Wikipedia
                </a>
              ) : null}
            </div>
          ) : null}
          <dl className="pp-stats" data-testid="person-stats">
            {stats.map((stat) => (
              <div key={stat.id} className="pp-stat" data-testid={`person-stat-${stat.id}`}>
                <dt className="pp-stat-label">{stat.label}</dt>
                <dd className="pp-stat-value">{stat.value}</dd>
              </div>
            ))}
          </dl>
        </div>

        <aside className="pp-aside">
          {startWith?.sentence ? (
            <CuratorWhyCard
              curator={person.curator}
              reason={{ sentence: startWith.sentence, seed_title: startWith.seed_title }}
              title={name}
              eyebrow="where to start"
              askHref={`/chat?prefill=${encodeURIComponent(`Where should I start with ${name}?`)}`}
              className="pp-curator"
              testId="person-curator"
            />
          ) : null}
          <div className="pp-actions">
            {playable.length ? (
              <button
                type="button"
                className="td-btn-ghost pp-play"
                onClick={playSomething}
                data-testid="person-play-something"
              >
                <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                  shuffle
                </span>
                Play something of theirs
              </button>
            ) : null}
            <button
              type="button"
              className="td-icon-btn"
              aria-label="Share"
              title="Share"
              onClick={share}
              data-testid="person-share"
            >
              <span className="material-symbols-outlined td-btn-icon" aria-hidden="true">
                ios_share
              </span>
            </button>
          </div>
        </aside>
      </section>

      <p className="pp-notice" role="status" aria-live="polite" data-testid="person-notice">
        {notice}
      </p>

      <section
        className="pp-section"
        data-testid="person-library"
        aria-labelledby="pp-library-title"
      >
        <header className="pp-sechead">
          <h2 className="pp-sectitle" id="pp-library-title">
            In your library <span className="pp-count">· {grid.length}</span>
          </h2>
          {tabs.length > 2 ? (
            <div
              className="pp-tabs"
              role="tablist"
              aria-label="Credit role"
              data-testid="person-role-filters"
            >
              {tabs.map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={role === tab.id}
                  className={`pp-tab${role === tab.id ? " is-on" : ""}`}
                  data-testid={`person-role-${tab.id}`}
                  onClick={() => setRole(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          ) : null}
        </header>

        {grid.length ? (
          <ul className="pp-grid" data-testid="person-title-grid">
            {grid.map((item: any) => (
              <li
                key={`${item.media_type}-${item.tmdb_id || item.rating_key || item.title}`}
                className="pp-card"
              >
                <TitleDetailLink
                  item={{ ...item, in_library: true }}
                  className="pp-card-link"
                  data-testid="person-title-card"
                >
                  <span className="pp-poster">
                    <PosterArt
                      posterUrl={item.poster_url}
                      title={item.title}
                      year={item.year}
                      itemId={item.id || item.rating_key || item.tmdb_id}
                    />
                    {item.watched ? (
                      <span
                        className="pp-watched"
                        data-testid="person-watched-badge"
                        title="You've watched this"
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          check
                        </span>
                        <span className="sr-only">Watched</span>
                      </span>
                    ) : null}
                  </span>
                  <span className="pp-card-title">{item.title || "Untitled"}</span>
                  <span className="pp-card-role">{personCardRole(item)}</span>
                </TitleDetailLink>
              </li>
            ))}
          </ul>
        ) : (
          <div data-testid="person-library-empty">
            <EmptyState
              title="Nothing credited here"
              body={EMPTY_LIBRARY_COPY}
              isOwner={isOwner}
              testId="person-library-empty-kit"
            />
          </div>
        )}
      </section>

      {showBeyondCard && !beyondShown ? (
        <section className="pp-beyond" data-testid="person-beyond-card">
          <span className="material-symbols-outlined pp-beyond-icon" aria-hidden="true">
            travel_explore
          </span>
          <div className="pp-beyond-copy">
            <p className="pp-beyond-title">{beyondHeadline(name, beyondCount ?? 0)}</p>
            <p className="pp-beyond-sub">
              {beyond.status === BEYOND_STATUS.error
                ? "Could not search beyond the collection. Try again."
                : beyond.status === BEYOND_STATUS.empty
                  ? "Nothing more turned up."
                  : "Search beyond looks them up on Wikidata. Nothing is added unless someone queues it."}
            </p>
          </div>
          <button
            type="button"
            className="td-btn-ghost pp-beyond-btn"
            onClick={runBeyond}
            disabled={beyond.status === BEYOND_STATUS.loading}
            data-testid="person-beyond-run"
          >
            {beyond.status === BEYOND_STATUS.loading ? "Searching…" : "Search beyond"}
          </button>
        </section>
      ) : null}

      {beyondShown ? (
        <section
          className="pp-section"
          data-testid="person-beyond"
          aria-labelledby="pp-beyond-title"
        >
          <header className="pp-sechead">
            <h2 className="pp-sectitle" id="pp-beyond-title">
              Beyond your collection <span className="pp-count">· {beyond.total}</span>
            </h2>
            {beyond.items.length > BEYOND_PREVIEW ? (
              <button
                type="button"
                className="pp-more"
                onClick={() => setShowAllBeyond((open) => !open)}
                data-testid="person-beyond-show-all"
              >
                {showAllBeyond ? "Show fewer" : `Show all ${beyond.items.length}`}
              </button>
            ) : null}
          </header>
          <RequestRulesHint
            remainingCopy={requestRules.remainingCopy}
            ownerName={requestRules.ownerName}
            heldTitles={requestRules.heldTitles}
          />
          <ul className="pp-grid">
            {beyondItems.map((item, idx) => {
              const key = beyondKey(item, idx);
              const action = cardActions[key];
              const held = titleIsHeld(item.title, requestRules.heldTitles);
              const waiting =
                held ||
                (action?.state === "done" && String(action.label || "").startsWith("Waiting for"));
              const queued = (!waiting && action?.state === "done") || !isBeyondItemAcquirable(item);
              const canAcquire = !queued && !waiting && beyondItemShowsAcquire(item, capability);
              return (
                <li
                  key={key}
                  className="pp-card pp-card--out"
                  data-testid="person-beyond-card-item"
                >
                  <TitleDetailLink item={item} className="pp-card-link">
                    <span className="pp-poster">
                      <PosterArt
                        posterUrl={item.poster_url}
                        title={item.title}
                        year={item.year}
                        itemId={item.tmdb_id}
                      />
                    </span>
                    <span className="pp-card-title">{item.title || "Untitled"}</span>
                    <span className="pp-card-role">
                      {[item.year, (item as any).role].filter(Boolean).join(" · ")}
                    </span>
                  </TitleDetailLink>
                  {waiting ? (
                    <span className="pp-queue-state" data-testid="person-beyond-waiting">
                      {action?.state === "done" ? action.label : waitingLabel(requestRules.ownerName)}
                    </span>
                  ) : queued ? (
                    <span className="pp-queue-state" data-testid="person-beyond-in-queue">
                      In queue
                    </span>
                  ) : canAcquire ? (
                    <button
                      type="button"
                      className="pp-add"
                      disabled={action?.state === "busy"}
                      onClick={() => acquire(item, key)}
                      data-testid="person-beyond-add"
                    >
                      <span className="material-symbols-outlined" aria-hidden="true">
                        add_circle
                      </span>
                      {action?.state === "busy" ? "Adding…" : "Add to queue"}
                    </button>
                  ) : null}
                  {action?.state === "error" ? (
                    <span className="pp-add-error">{action.message}</span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}
    </div>,
  );
}
