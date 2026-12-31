import { prefersReducedMotion } from "../../lib/statesKit";
import { useDelayedShow } from "./useDelayedShow";

export type SkeletonKind = "card" | "hero" | "line" | "row";

type SkeletonProps = {
  kind?: SkeletonKind;
  count?: number;
  delayMs?: number;
  testId?: string;
  label?: string;
};

export default function Skeleton({
  kind = "line",
  count = 1,
  delayMs,
  testId = "states-skeleton",
  label = "Loading",
}: SkeletonProps) {
  const shown = useDelayedShow(true, delayMs);
  const still = prefersReducedMotion();
  if (!shown) return null;
  const items = Array.from({ length: Math.max(1, count) }, (_, index) => index);
  return (
    <div
      className={`pj-skel-block pj-skel-block--${kind}${still ? " is-still" : ""}`}
      data-testid={testId}
      aria-busy="true"
      aria-label={label}
    >
      {items.map((index) => (
        <span key={index} className={`pj-skel pj-skel--${kind}`} />
      ))}
    </div>
  );
}
