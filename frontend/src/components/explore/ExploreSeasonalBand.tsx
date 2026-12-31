import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import PosterArt from "../PosterArt";
import PosterActionMenu from "../PosterActionMenu";
import TitleDetailLink from "../TitleDetailLink";
import ExploreRailScroller from "./ExploreRailScroller";
import { titleDetailPath } from "../../lib/titleLinks.js";
import {
  computeSeasonalWhyPosition,
  shelfPickRole,
  type SeasonalWhyPosition,
} from "../../lib/seasonalShelves";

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

const HOVER_CLOSE_DELAY_MS = 90;

export default function ExploreSeasonalBand({ items, meta }: ExploreSeasonalBandProps) {
  const baseId = useId();
  const [pinnedIdx, setPinnedIdx] = useState<number | null>(null);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const [popoverPos, setPopoverPos] = useState<SeasonalWhyPosition | null>(null);
  const posterRefs = useRef<Array<HTMLDivElement | null>>([]);
  const popoverRef = useRef<HTMLDivElement | null>(null);
  const closeTimerRef = useRef<number | null>(null);

  const activeIdx = pinnedIdx ?? hoverIdx;

  const cancelHoverClose = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const scheduleHoverClose = useCallback(() => {
    cancelHoverClose();
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setHoverIdx(null);
    }, HOVER_CLOSE_DELAY_MS);
  }, [cancelHoverClose]);

  useEffect(() => () => cancelHoverClose(), [cancelHoverClose]);

  const updatePosition = useCallback(() => {
    if (activeIdx === null) {
      setPopoverPos(null);
      return;
    }
    const anchorEl = posterRefs.current[activeIdx];
    const popEl = popoverRef.current;
    if (!anchorEl || !popEl) return;
    const rect = anchorEl.getBoundingClientRect();
    if (
      rect.bottom < 0 ||
      rect.top > window.innerHeight ||
      rect.right < 0 ||
      rect.left > window.innerWidth
    ) {
      setPinnedIdx(null);
      setHoverIdx(null);
      setPopoverPos(null);
      return;
    }
    const popRect = popEl.getBoundingClientRect();
    const width = popRect.width || Math.min(320, window.innerWidth - 24);
    const height = popRect.height || 140;
    setPopoverPos(
      computeSeasonalWhyPosition({
        anchor: {
          top: rect.top,
          left: rect.left,
          right: rect.right,
          bottom: rect.bottom,
          width: rect.width,
          height: rect.height,
        },
        popover: { width, height },
        viewport: { width: window.innerWidth, height: window.innerHeight },
      }),
    );
  }, [activeIdx]);

  useLayoutEffect(() => {
    updatePosition();
  }, [updatePosition]);

  useEffect(() => {
    if (activeIdx === null) return undefined;
    const onScrollOrResize = () => updatePosition();
    window.addEventListener("scroll", onScrollOrResize, { capture: true, passive: true });
    window.addEventListener("resize", onScrollOrResize, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
    };
  }, [activeIdx, updatePosition]);

  useEffect(() => {
    if (activeIdx === null) return undefined;
    const close = (event: Event) => {
      const target = event.target as Element | null;
      if (target?.closest?.(".ex-seasonal-why-btn") || target?.closest?.(".ex-seasonal-why")) {
        return;
      }
      setPinnedIdx(null);
      setHoverIdx(null);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setPinnedIdx(null);
        setHoverIdx(null);
      }
    };
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", onKey);
    };
  }, [activeIdx]);

  if (!items.length) return null;

  const label = String(meta?.label || meta?.shelf_name || "Seasonal").trim();
  const eyebrow = `The ${label} shelf is up`;
  const theme = String(meta?.theme || meta?.subtitle || meta?.blurb || "").trim();
  const until = String(meta?.until || meta?.ends_on || "").trim();
  const countText = `${items.length} ${items.length === 1 ? "pick" : "picks"}`;
  const metaLine = until ? `${countText} · until ${until}` : countText;

  const activeItem = activeIdx !== null ? items[activeIdx] : null;
  const activeReason = activeItem ? seasonalPickReason(activeItem) : null;
  const activeWhyId = activeIdx !== null ? `${baseId}-why-${activeIdx}` : undefined;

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
          const isPinned = pinnedIdx === idx;
          const inner = (
            <>
              <div
                className="ex-poster-120"
                ref={(el) => {
                  posterRefs.current[idx] = el;
                }}
              >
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
              <PosterActionMenu item={item} />
              {reason ? (
                <button
                  type="button"
                  className="ex-seasonal-why-btn"
                  aria-label={`Why ${item.title || "this pick"}?`}
                  aria-expanded={isPinned}
                  aria-controls={whyId}
                  data-testid="ex-seasonal-why-btn"
                  onMouseEnter={() => {
                    cancelHoverClose();
                    setHoverIdx(idx);
                  }}
                  onMouseLeave={scheduleHoverClose}
                  onClick={() => {
                    cancelHoverClose();
                    setPinnedIdx(isPinned ? null : idx);
                    if (isPinned) setHoverIdx(null);
                  }}
                >
                  ?
                </button>
              ) : null}
            </article>
          );
        })}
      </ExploreRailScroller>

      {activeReason && activeWhyId ? (
        <div
          ref={popoverRef}
          id={activeWhyId}
          className="ex-seasonal-why is-open"
          role="note"
          data-testid="ex-seasonal-why"
          data-placement={popoverPos?.placement || "right"}
          style={
            popoverPos
              ? { top: `${popoverPos.top}px`, left: `${popoverPos.left}px` }
              : { visibility: "hidden", top: "0px", left: "0px" }
          }
          onMouseEnter={cancelHoverClose}
          onMouseLeave={scheduleHoverClose}
        >
          {activeReason.role ? <p className="ex-seasonal-why-role">{activeReason.role}</p> : null}
          {activeItem?.title ? (
            <p className="ex-seasonal-why-title">{String(activeItem.title)}</p>
          ) : null}
          <p className="ex-seasonal-why-text">{activeReason.text}</p>
        </div>
      ) : null}
    </section>
  );
}
