import { useEffect, useRef, type ReactNode } from "react";

export interface ExploreRailScrollerProps {
  ariaLabel: string;
  children: ReactNode;
  className?: string;
  testId?: string;
  /** Called when the track is scrolled near its end (or doesn't fill its width), to load more. */
  onNearEnd?: () => void;
}

/**
 * Horizontal trackpad/touch scroller with hover arrow buttons on desktop
 * and keyboard ArrowLeft/ArrowRight scrolling.
 */
export default function ExploreRailScroller({
  ariaLabel,
  children,
  className = "",
  testId,
  onNearEnd,
}: ExploreRailScrollerProps) {
  const trackRef = useRef<HTMLDivElement | null>(null);

  function checkNearEnd() {
    const node = trackRef.current;
    if (!node || !onNearEnd) return;
    if (node.scrollLeft + node.clientWidth >= node.scrollWidth - node.clientWidth) onNearEnd();
  }

  // A short track (nothing to scroll) asks for more straight away.
  useEffect(() => {
    checkNearEnd();
  });

  function scrollByDir(dir: -1 | 1) {
    const node = trackRef.current;
    if (!node) return;
    const step = Math.max(280, Math.round(node.clientWidth * 0.72));
    node.scrollBy({ left: dir * step, behavior: "smooth" });
  }

  function onTrackKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key === "ArrowRight") {
      scrollByDir(1);
    } else if (event.key === "ArrowLeft") {
      scrollByDir(-1);
    }
  }

  return (
    <div className={`ex-rail-wrap ${className}`.trim()}>
      <button
        type="button"
        className="ex-rail-arrow ex-rail-arrow-prev"
        aria-label={`Scroll ${ariaLabel} left`}
        onClick={() => scrollByDir(-1)}
        tabIndex={-1}
      >
        <span className="material-symbols-outlined ex-icon-md" aria-hidden="true">
          chevron_left
        </span>
      </button>

      <div
        ref={trackRef}
        role="list"
        aria-label={ariaLabel}
        className="ex-rail-track"
        onKeyDown={onTrackKeyDown}
        onScroll={onNearEnd ? checkNearEnd : undefined}
        data-testid={testId}
      >
        {children}
      </div>

      <button
        type="button"
        className="ex-rail-arrow ex-rail-arrow-next"
        aria-label={`Scroll ${ariaLabel} right`}
        onClick={() => scrollByDir(1)}
        tabIndex={-1}
      >
        <span className="material-symbols-outlined ex-icon-md" aria-hidden="true">
          chevron_right
        </span>
      </button>
    </div>
  );
}
