import { useState } from "react";
import { getPlaybackPlan, queryLibrary } from "../../api/client";
import { PLAY_PLAN_PROFILES, describePlaybackPlan } from "../../lib/ownerTools";
import { EmptyState, InlineBusy, PartError, Skeleton } from "../states";
import ActionError from "../states/ActionError";

type Hit = {
  rating_key?: string;
  title?: string;
  year?: number | string | null;
};

export default function PlayabilityCheckTitle() {
  const [query, setQuery] = useState("");
  const [profile, setProfile] = useState("chrome");
  const [hits, setHits] = useState<Hit[]>([]);
  const [picked, setPicked] = useState<Hit | null>(null);
  const [plan, setPlan] = useState<Record<string, unknown> | null>(null);
  const [searching, setSearching] = useState(false);
  const [checking, setChecking] = useState(false);
  const [searchError, setSearchError] = useState("");
  const [planError, setPlanError] = useState("");
  const [searched, setSearched] = useState(false);

  async function search() {
    const q = query.trim();
    if (!q) return;
    setSearching(true);
    setSearchError("");
    setPlan(null);
    setPicked(null);
    setPlanError("");
    try {
      const body = await queryLibrary({ query: q, limit: 8, sort: "relevance" });
      const items = Array.isArray(body?.items) ? body.items : [];
      setHits(
        items
          .map((row: Hit) => ({
            rating_key: String(row.rating_key || ""),
            title: String(row.title || "Untitled"),
            year: row.year,
          }))
          .filter((row: Hit) => row.rating_key),
      );
      setSearched(true);
    } catch (error) {
      setHits([]);
      setSearched(true);
      setSearchError(
        (error as { message?: string }).message || "The library search did not answer.",
      );
    } finally {
      setSearching(false);
    }
  }

  async function check(hit: Hit) {
    if (!hit.rating_key) return;
    setPicked(hit);
    setChecking(true);
    setPlan(null);
    setPlanError("");
    try {
      const body = await getPlaybackPlan(hit.rating_key, profile);
      setPlan(body as Record<string, unknown>);
    } catch (error) {
      setPlanError((error as { message?: string }).message || "The playback plan did not load.");
    } finally {
      setChecking(false);
    }
  }

  const described = plan ? describePlaybackPlan(plan) : null;
  const pickedLabel = picked ? `${picked.title}${picked.year ? ` (${picked.year})` : ""}` : "";

  return (
    <section className="owner-tool-card" data-testid="playability-check-title">
      <h2>Check a title</h2>
      <p className="owner-tool-lead">
        Search a title and see how it would play on this server, and why. Nothing is started.
      </p>
      <form
        className="owner-tool-search"
        onSubmit={(event) => {
          event.preventDefault();
          void search();
        }}
      >
        <label htmlFor="playability-check-query">
          Title
          <input
            id="playability-check-query"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            data-testid="playability-check-query"
            autoComplete="off"
          />
        </label>
        <label htmlFor="playability-check-profile">
          Device
          <select
            id="playability-check-profile"
            value={profile}
            onChange={(event) => setProfile(event.target.value)}
            data-testid="playability-check-profile"
          >
            {PLAY_PLAN_PROFILES.map((row) => (
              <option key={row.id} value={row.id}>
                {row.label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          className="primary"
          data-testid="playability-check-search"
          disabled={searching}
        >
          {searching ? "Searching…" : "Search"}
        </button>
      </form>
      {searching ? <Skeleton kind="row" count={3} testId="playability-check-wait" /> : null}
      {searchError ? (
        <PartError
          cause={searchError}
          onRetry={() => void search()}
          isOwner
          testId="playability-check-search-fail"
        />
      ) : null}
      {searched && !searching && !searchError && !hits.length ? (
        <EmptyState
          isOwner
          title="No titles matched"
          body="Search uses the library index. Try another word from the title."
          testId="playability-check-none"
        />
      ) : null}
      {hits.length ? (
        <ul className="owner-tool-hits" data-testid="playability-check-hits">
          {hits.map((hit) => (
            <li key={hit.rating_key}>
              <button
                type="button"
                className={picked?.rating_key === hit.rating_key ? "is-picked" : ""}
                data-testid={`playability-check-hit-${hit.rating_key}`}
                onClick={() => void check(hit)}
              >
                {hit.title}
                {hit.year ? ` (${hit.year})` : ""}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {checking ? (
        <InlineBusy label="Checking how it would play…" testId="playability-check-busy" />
      ) : null}
      {planError ? <ActionError message={planError} testId="playability-check-plan-fail" /> : null}
      {described && picked ? (
        <div className="owner-tool-plan" data-testid="playability-check-plan">
          <p data-testid="playability-check-headline">
            {pickedLabel}: {described.headline}
          </p>
          {described.why ? (
            <p className="owner-tool-lead" data-testid="playability-check-why">
              {described.why}
            </p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
