import { useEffect, useState, useSyncExternalStore } from "react";
import { isWorking, noteGesture, subscribeWorking } from "../lib/working.js";

/** Quick answers show nothing; the line is for a wait you would notice. */
const SHOW_AFTER_MS = 250;

/** A thin moving line at the top of every page while something you asked for loads. */
export default function WorkingBar() {
  const working = useSyncExternalStore(subscribeWorking, isWorking, () => false);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    const options = { capture: true, passive: true } as const;
    const events = ["pointerdown", "pointerup", "keydown", "change", "popstate"] as const;
    for (const name of events) window.addEventListener(name, noteGesture, options);
    return () => {
      for (const name of events) window.removeEventListener(name, noteGesture, options);
    };
  }, []);

  useEffect(() => {
    if (!working) {
      setShown(false);
      return undefined;
    }
    const timer = setTimeout(() => setShown(true), SHOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [working]);

  if (!shown) return null;
  return (
    <div className="working-bar" role="progressbar" aria-label="Loading" data-testid="working-bar">
      <span />
    </div>
  );
}
