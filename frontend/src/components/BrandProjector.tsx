/**
 * The stacked-reels line mark (design/brand/mark.svg) for 48 px and up:
 * glass door, empty/setup moments. Inline so it follows --pj-* tokens,
 * its reels turn via --pj-reel-idle / --pj-reel-busy, and its lensring + beam
 * share the lamp's sputter (.fx-lamp / .fx-beam).
 */
export default function BrandProjector({ size = 56 }: { size?: number }) {
  return (
    <svg
      className="brand-lamp-svg brand-projector"
      viewBox="0 0 64 64"
      width={size}
      height={size}
      focusable="false"
      aria-hidden="true"
      data-testid="brand-projector"
    >
      <g className="beam fx-beam">
        <path className="brand-beam-path" d="M49,27.5 L64,22 L64,42 L49,36.5 Z" />
      </g>
      <path className="brand-stroke" d="M24,30 L33,28 M24,34 L33,36" strokeWidth="1.68" fill="none" />
      <g className="reel reel-top" style={{ transformOrigin: "21px 17px" }}>
        <circle className="brand-cut brand-stroke" cx="21" cy="17" r="14" strokeWidth="2.8" />
        <circle className="brand-stroke" cx="21" cy="10" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="27.66" cy="14.84" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="25.11" cy="22.66" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="16.89" cy="22.66" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="14.34" cy="14.84" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-ink" cx="21" cy="17" r="1.68" />
      </g>
      <g className="reel reel-bot" style={{ transformOrigin: "21px 47px" }}>
        <circle className="brand-cut brand-stroke" cx="21" cy="47" r="14" strokeWidth="2.8" />
        <circle className="brand-stroke" cx="21" cy="40" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="27.66" cy="44.84" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="25.11" cy="52.66" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="16.89" cy="52.66" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-stroke" cx="14.34" cy="44.84" r="3.08" fill="none" strokeWidth="1.96" />
        <circle className="brand-ink" cx="21" cy="47" r="1.68" />
      </g>
      <rect className="brand-cut brand-stroke" x="31" y="24" width="12" height="16" rx="2" strokeWidth="2.8" />
      <circle className="brand-ink" cx="37" cy="32" r="2.4" />
      <g className="fx-lamp">
        <rect className="lensring bm-lamp" x="43" y="27.5" width="6" height="9" rx="1.2" />
      </g>
    </svg>
  );
}
