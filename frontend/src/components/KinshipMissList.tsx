import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getKinshipMissList } from "../api/client";
import { formatKinshipMissHit, kinshipMissWhyLabel } from "../lib/kinshipMiss.js";
import { titleDetailPath } from "../lib/titleLinks.js";
import SectionHelp from "./SectionHelp";

type KinshipMissItem = {
  item_id?: string | number;
  href?: string;
  poster_url?: string;
  title?: string;
  year?: string | number;
  why_queued?: string;
  reason?: string;
  hit_count?: number;
  last_miss?: string;
  tmdb_id?: string | number;
  rating_key?: string | number;
};

type KinshipMissPayload = {
  items?: KinshipMissItem[];
  note?: string;
};

function errorMessage(err: unknown) {
  return err instanceof Error ? (err as { message?: string }).message : "message" in (err as object) ? String((err as { message: unknown }).message) : String(err);
}

/**
 * Human list of titles someone opened to an empty More Like This / Related /
 * bridge shelf. Demand, not a grade — no auto-repair.
 */
export default function KinshipMissList() {
  const [payload, setPayload] = useState<KinshipMissPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  // Closed until asked for: fifty rows and posters are a lot to fetch for a list few people need.
  const [opened, setOpened] = useState(false);

  useEffect(() => {
    if (!opened) return undefined;
    let cancelled = false;
    setLoading(true);
    getKinshipMissList({ limit: 50 })
      .then((data: KinshipMissPayload) => {
        if (cancelled) return;
        setPayload(data);
        setError("");
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setPayload(null);
        setError(errorMessage(err) || "Could not load empty-shelf demand.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [opened]);

  const items = Array.isArray(payload?.items) ? payload.items : [];

  return (
    <details
      className="dash-panel kinship-miss-panel"
      data-testid="kinship-miss-list"
      onToggle={(event) => {
        if (event.currentTarget.open) setOpened(true);
      }}
    >
      <summary className="kinship-miss-head">
        <h3 className="dash-panel-title">Films with no related titles</h3>
      </summary>
      <div className="grooming-panel-title-row">
        <p className="status status-secondary kinship-miss-blurb">
          {payload?.note ||
            "Demand, not a grade. Idle catch-up prefers these titles. Nothing is auto-repaired."}
        </p>
        <SectionHelp label="About empty-shelf demand" testId="kinship-miss-section-help">
          <p>
            “Empty More Like This”: titles someone opened when More Like This, Related titles, or a
            recommendation bridge had no named peers. Hit counts are demand, not a
            grade. Idle catch-up prefers them — nothing is auto-repaired.
          </p>
        </SectionHelp>
      </div>
      {loading ? (
        <div className="dash-skeleton" aria-label="Loading empty-shelf demand">
          <div className="dash-skeleton-bar" />
          <div className="dash-skeleton-bar short" />
        </div>
      ) : error ? (
        <p className="dash-panel-error">{error}</p>
      ) : items.length ? (
        <ul className="kinship-miss-items">
          {items.map((item: KinshipMissItem) => {
            const href = item.href || titleDetailPath(item);
            const body = (
              <>
                {item.poster_url ? (
                  <img
                    className="kinship-miss-poster"
                    src={item.poster_url}
                    alt=""
                    width="40"
                    height="60"
                  />
                ) : (
                  <span className="kinship-miss-poster kinship-miss-poster-empty" />
                )}
                <span className="kinship-miss-copy">
                  <span className="kinship-miss-title">
                    {item.title}
                    {item.year ? ` (${item.year})` : ""}
                  </span>
                  <span className="kinship-miss-meta">
                    {kinshipMissWhyLabel(item.why_queued || item.reason)} ·{" "}
                    {formatKinshipMissHit(item.hit_count)}
                    {item.last_miss ? ` · last ${item.last_miss}` : ""}
                  </span>
                </span>
              </>
            );
            return (
              <li key={item.item_id} className="kinship-miss-item">
                {href ? (
                  <Link to={href} className="kinship-miss-link">
                    {body}
                  </Link>
                ) : (
                  <div className="kinship-miss-link">{body}</div>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="dash-empty">No empty-shelf demand queued.</p>
      )}
    </details>
  );
}
