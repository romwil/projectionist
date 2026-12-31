import { useEffect, useState } from "react";
import { SKELETON_DELAY_MS } from "../../lib/statesKit";

/** Fast loads show nothing; the placeholder appears after the delay. */
export function useDelayedShow(active: boolean, delayMs = SKELETON_DELAY_MS): boolean {
  const [shown, setShown] = useState(false);

  useEffect(() => {
    if (!active) {
      setShown(false);
      return undefined;
    }
    const timer = window.setTimeout(() => setShown(true), delayMs);
    return () => window.clearTimeout(timer);
  }, [active, delayMs]);

  return shown;
}
