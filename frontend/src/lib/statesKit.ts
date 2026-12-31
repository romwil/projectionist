/** Shared timing and voice rules for the states kit. */

export const SKELETON_DELAY_MS = 150;

export function prefersReducedMotion(
  media: { matches: boolean } | null | undefined = typeof window !== "undefined"
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null,
): boolean {
  return Boolean(media?.matches);
}

export function skeletonShouldShow(elapsedMs: number, delayMs = SKELETON_DELAY_MS): boolean {
  return elapsedMs >= delayMs;
}

export function emptyVoice(isOwner: boolean): "owner" | "member" {
  return isOwner ? "owner" : "member";
}

export function ownerSeesDetails(isOwner: boolean): boolean {
  return Boolean(isOwner);
}
