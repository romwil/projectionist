import { useEffect, useRef, useState } from "react";

/**
 * The small stacked-reels projector mark (design/brand/mark-small.svg: solid
 * stacked reels, gate body, tungsten lensring and beam), inline so CSS can
 * theme its parts (--pj-*) and animate the lamp (.fx-lamp / .fx-beam).
 * Used at 16–32 px (top bar, auth wordmark). Solid reels never spin.
 *
 * The lamp's life (design/specs/brand.md): Strike once per app start, then
 * Sputter at rest, and a Shutter shimmer every 45–90 s. The curator working,
 * server unreachable (offline), and an error take over; reduced motion turns
 * all of it off (CSS).
 */

let struck = false;

/** Next shimmer delay, 45–90 s, randomised per page load. */
export function nextShimmerDelayMs(random: () => number = Math.random): number {
  return Math.round(45_000 + random() * 45_000);
}

export const SHIMMER_MS = 1600;

type BrandLampProps = {
  pulse: string;
  /** Disable all lamp animation (for static decorative 16–32 px marks). */
  staticMark?: boolean;
};

export default function BrandLamp({ pulse, staticMark = false }: BrandLampProps) {
  // Strike plays on the first mark of this page load only.
  const [strike] = useState(() => {
    if (staticMark || struck) return false;
    struck = true;
    return true;
  });
  const [shimmer, setShimmer] = useState(false);
  const timers = useRef<number[]>([]);

  useEffect(() => {
    if (staticMark) return undefined;
    const list = timers.current;
    const schedule = () => {
      const t = window.setTimeout(() => {
        setShimmer(true);
        const off = window.setTimeout(() => {
          setShimmer(false);
          schedule();
        }, SHIMMER_MS);
        list.push(off);
      }, nextShimmerDelayMs());
      list.push(t);
    };
    schedule();
    return () => {
      list.forEach((t) => window.clearTimeout(t));
      list.length = 0;
    };
  }, [staticMark]);

  const classes = ["brand-lamp-svg", "brand-mark-small"];
  if (staticMark) classes.push("brand-mark-static");
  if (strike) classes.push("fx-strike");
  if (shimmer) classes.push("fx-shimmer");
  classes.push(`is-${pulse}`);

  return (
    <svg
      className={classes.join(" ")}
      viewBox="0 0 64 64"
      width="1em"
      height="1em"
      focusable="false"
      aria-hidden="true"
    >
      {/* The wedge of light leaving the lens (fx-beam) */}
      <g className="beam fx-beam">
        <path className="brand-beam-path" d="M49,27.5 L64,22 L64,42 L49,36.5 Z" />
      </g>
      {/* Top solid reel */}
      <circle className="brand-ink" cx="21" cy="17" r="14.5" />
      <circle className="brand-cut" cx="21" cy="9.46" r="3.62" />
      <circle className="brand-cut" cx="27.53" cy="20.77" r="3.62" />
      <circle className="brand-cut" cx="14.47" cy="20.77" r="3.62" />
      <circle className="brand-cut" cx="21" cy="17" r="1.74" />
      {/* Bottom solid reel */}
      <circle className="brand-ink" cx="21" cy="47" r="14.5" />
      <circle className="brand-cut" cx="21" cy="39.46" r="3.62" />
      <circle className="brand-cut" cx="27.53" cy="50.77" r="3.62" />
      <circle className="brand-cut" cx="14.47" cy="50.77" r="3.62" />
      <circle className="brand-cut" cx="21" cy="47" r="1.74" />
      {/* Gate body */}
      <rect className="brand-ink" x="31" y="24" width="12" height="16" rx="2" />
      {/* Tungsten lensring (fx-lamp) */}
      <g className="fx-lamp">
        <rect className="lensring bm-lamp" x="43" y="27.5" width="6" height="9" rx="1.2" />
      </g>
    </svg>
  );
}
