import { useEffect, useId, useState } from "react";
import PosterArt from "../PosterArt";
import TitleDetailLink from "../TitleDetailLink";
import ExploreRailScroller from "./ExploreRailScroller";
import { titleDetailPath } from "../../lib/titleLinks.js";
import { shelfPickRole } from "../../lib/seasonalShelves";

/** The curator's reason for one pick: its role and its note (or the signal it matched). */
export function seasonalPickReason(item: Record<string, any>): { role: string; text: string } | null {
  const role = shelfPickRole(String(item?.shelf_role || item?.role || ""));
  const text = String(item?.curator_note || item?.why || item?.matched_because || "").trim();
  if (!text) return null;
  return { role, text };
}

export interface ExploreSeasonalBandProps {
  items: Array<Record<string, any>>;
  meta?: Record<string, any> | null;
}

export default function ExploreSeasonalBand({ items, meta }: ExploreSeasonalBandProps) {
  const baseId = useId();
  const [openIdx, setOpenIdx] = useState<number | null>(null);

  useEffect(() => {
    if (openIdx === null) return undefined;
    const close = (event: Event) => {
      const target = event.target as Element | null;
      if (target?.closest?.(".ex-seasonal-why-btn")) return;
      setOpenIdx(null);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpenIdx(null);
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", onKey);
    };
  }, [openIdx]);

  if (!items.length) return null;

  const label = String(meta?.label || meta?.shelf_name || "Seasonal").trim();
  const eyebrow = `The ${label} shelf is up`;
  const theme = String(meta?.theme || meta?.subtitle || meta?.blurb || "").trim();
  const until = String(meta?.until || meta?.ends_on || "").trim();
  const countText = `${items.length} ${items.length === 1 ? "pick" : "picks"}`;
  const metaLine = until ? `${countText} · until ${until}` : countText;

  return (
    <section
      className="ex-section ex-seasonal-band"
      aria-label={eyebrow}
      data-testid="ex-section-seasonal"
    >
      <div className="ex-seasonal-head">
        <div>
          <p className="ex-seasonal-eyebrow">{eyebrow}</p>
          {theme ? <h2 className="ex-seasonal-theme">{theme}</h2> : null}
        </div>
        <p className="ex-seasonal-meta">{metaLine}</p>
      </div>

      <ExploreRailScroller ariaLabel={`${label} shelf`} testId="ex-seasonal-track">
        {items.map((raw, idx) => {
          const item: Record<string, any> = { ...raw, in_library: raw.in_library ?? true };
          const path = titleDetailPath(item as any);
          const reason = seasonalPickReason(item);
          const whyId = `${baseId}-why-${idx}`;
          const open = openIdx === idx;
          const inner = (
            <>
              <div className="ex-poster-120">
                <PosterArt
                  posterUrl={item.poster_url}
                  title={item.title}
                  year={item.year}
                  itemId={item.id || item.rating_key || item.tmdb_id}
                />
              </div>
              <p className="ex-card-title">{item.title || "Untitled"}</p>
            </>
          );
          return (
            <article
              key={`${item.rating_key || item.tmdb_id || item.title}-${idx}`}
              role="listitem"
              className="ex-poster-card ex-poster-card-120 ex-seasonal-card"
            >
              {path ? (
                <TitleDetailLink item={item as any} className="ex-poster-link">
                  {inner}
                </TitleDetailLink>
              ) : (
                <div className="ex-poster-link">{inner}</div>
              )}
              {reason ? (
                <>
                  <button
                    type="button"
                    className="ex-seasonal-why-btn"
                    aria-label={`Why ${item.title || "this pick"}?`}
                    aria-expanded={open}
                    aria-controls={whyId}
                    data-testid="ex-seasonal-why-btn"
                    onClick={() => setOpenIdx(open ? null : idx)}
                  >
                    ?
                  </button>
                  <div
                    id={whyId}
                    className={`ex-seasonal-why${open ? " is-open" : ""}`}
                    role="note"
                    data-testid="ex-seasonal-why"
                  >
                    {reason.role ? <p className="ex-seasonal-why-role">{reason.role}</p> : null}
                    <p className="ex-seasonal-why-text">{reason.text}</p>
                  </div>
                </>
              ) : null}
            </article>
          );
        })}
      </ExploreRailScroller>
    </section>
  );
}
