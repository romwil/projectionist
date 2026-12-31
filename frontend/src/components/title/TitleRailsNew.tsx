import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { getTitleRelations } from "../../api/client";
import {
  itemMatchesDeletedMedia,
  subscribeLibraryItemsDeleted,
} from "../../lib/exploreHubCache.js";
import { hasSpecificStoryLink } from "../../lib/relationUx.js";
import { titleDetailPath } from "../../lib/titleLinks.js";
import { isRelatedRailHash } from "../../lib/watchNew";
import Poster from "../Poster";
import { PartError, Skeleton } from "../states";
import TitleDetailLink from "../TitleDetailLink";
import { useAuthGate } from "../UserMenu";

export interface TitleRailsNewProps {
  mediaType?: string;
  itemId?: string;
  idType?: string;
  detail: Record<string, any>;
}

interface RailItem {
  id?: string | number;
  rating_key?: string;
  plex_rating_key?: string;
  tmdb_id?: number | string;
  tvdb_id?: number | string;
  media_type?: string;
  title?: string;
  year?: number | string;
  poster_url?: string;
  in_library?: boolean;
}

function RailPosterStrip({
  heading,
  subtitle,
  items,
  testId,
}: {
  heading: string;
  subtitle?: string;
  items: RailItem[];
  testId: string;
}) {
  if (!items.length) return null;
  return (
    <section className="td-rail" aria-label={heading} data-testid={testId}>
      <div className="td-rail-head">
        <h2 className="td-section-heading">{heading}</h2>
        {subtitle ? <span className="td-rail-sub">{subtitle}</span> : null}
      </div>
      <div className="td-rail-grid">
        {items.slice(0, 7).map((raw, idx) => {
          const item = { ...raw, in_library: raw.in_library ?? true };
          const path = titleDetailPath(item as any);
          const card = (
            <>
              <div className="td-rail-poster">
                <Poster
                  src={item.poster_url}
                  title={item.title}
                  year={item.year}
                  itemId={item.id || item.rating_key || item.tmdb_id}
                />
              </div>
              <p className="td-rail-title">{item.title || "Untitled"}</p>
              {item.year ? <p className="td-rail-year">{item.year}</p> : null}
            </>
          );
          return (
            <article
              key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
              className="td-rail-card"
            >
              {path ? (
                <TitleDetailLink item={item as any} className="td-rail-card-link">
                  {card}
                </TitleDetailLink>
              ) : (
                <div className="td-rail-card-link">{card}</div>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}

/**
 * At most three rails (each hidden when empty), reusing `getTitleRelations`:
 * 1. More like this (· connected by story, crew and era)
 * 2. Shared cast & crew
 * 3. More in <collection> (only when the title belongs to a collection)
 * Genre rail is intentionally dropped — genre links in Details cover it.
 */
export default function TitleRailsNew({
  mediaType,
  itemId,
  idType = "tmdb",
  detail,
}: TitleRailsNewProps) {
  const [relations, setRelations] = useState<any[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const railsRef = useRef<HTMLDivElement | null>(null);
  const { hash } = useLocation();
  const { isOwner } = useAuthGate({ redirect: false }) as { isOwner?: boolean };

  const inLibrary = Boolean(detail?.in_library);
  const collectionName = String(detail?.collection_name || "").trim();

  useEffect(() => {
    if (!inLibrary || !mediaType || !itemId) {
      setRelations([]);
      setLoadError("");
      return undefined;
    }
    let cancelled = false;
    setRelations(null);
    setLoadError("");
    getTitleRelations(mediaType, itemId, { idType, limit: 50 })
      .then((data) => {
        if (!cancelled) setRelations(Array.isArray(data?.items) ? data.items : []);
      })
      .catch((err: { message?: string }) => {
        if (!cancelled) {
          setRelations([]);
          setLoadError(err?.message || "Related titles didn't load.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [inLibrary, mediaType, itemId, idType, attempt]);

  useEffect(() => {
    return subscribeLibraryItemsDeleted((deleted) => {
      setRelations((prev) => {
        if (!prev) return prev;
        const next = prev.filter((edge) => !itemMatchesDeletedMedia(edge?.peer, deleted));
        return next.length === prev.length ? prev : next;
      });
    });
  }, []);

  const edges = relations || [];
  const specificPlot = edges.filter(
    (edge) => edge?.relation === "neighbor" && hasSpecificStoryLink(edge?.why),
  );
  const moreLike = (
    specificPlot.length > 0
      ? specificPlot
      : edges.filter((edge) => edge?.relation === "neighbor")
  )
    .map((edge) => edge?.peer)
    .filter(Boolean);

  const sharedCrew = edges
    .filter((edge) => ["shared_crew", "directed_by", "written_by"].includes(edge?.relation))
    .map((edge) => edge?.peer)
    .filter(Boolean);

  const collectionItems = collectionName
    ? edges
        .filter((edge) => edge?.relation === "collection")
        .map((edge) => edge?.peer)
        .filter(Boolean)
    : [];

  const hasRails = moreLike.length > 0 || sharedCrew.length > 0 || collectionItems.length > 0;

  useEffect(() => {
    if (!hasRails || !isRelatedRailHash(hash)) return;
    const node = railsRef.current;
    if (!node || typeof node.scrollIntoView !== "function") return;
    const reducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    node.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
  }, [hasRails, hash]);

  if (loadError) {
    return (
      <div className="td-rails" data-testid="td-rails-failed">
        <PartError
          cause={loadError}
          isOwner={Boolean(isOwner)}
          onRetry={() => setAttempt((n) => n + 1)}
          testId="td-rails-failed-box"
        />
      </div>
    );
  }

  if (relations === null) {
    return (
      <div className="td-rails" data-testid="td-rails-loading">
        <Skeleton kind="card" count={6} testId="td-rails-skeleton" label="Loading related titles" />
      </div>
    );
  }

  if (!hasRails) return null;

  return (
    <div id="related" ref={railsRef} className="td-rails" data-testid="td-rails">
      <RailPosterStrip
        heading="More like this"
        subtitle="· connected by story, crew and era"
        items={moreLike}
        testId="td-rail-more-like"
      />
      <RailPosterStrip heading="Shared cast & crew" items={sharedCrew} testId="td-rail-crew" />
      {collectionName ? (
        <RailPosterStrip
          heading={`More in ${collectionName}`}
          items={collectionItems}
          testId="td-rail-collection"
        />
      ) : null}
    </div>
  );
}
