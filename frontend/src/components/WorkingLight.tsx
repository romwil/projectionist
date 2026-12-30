import { useEffect, useState, useSyncExternalStore } from "react";
import BrandLamp from "./BrandLamp";
import { isWorking, noteGesture, subscribeWorking } from "../lib/working.js";

/** Quick answers show nothing; the light is for a wait you would notice. */
const SHOW_AFTER_MS = 250;

/** Pages with a Back bar have no icon to flicker, and a long page can have scrolled it away. */
function iconOnPage() {
  const marks = document.querySelectorAll('[data-testid="projectionist-brand-lamp"]');
  return Array.from(marks).some((mark) => {
    const box = mark.getBoundingClientRect();
    return box.width > 0 && box.right > 0 && box.left < window.innerWidth && box.bottom > 0;
  });
}

/** Flickers the lamp in the Projectionist icon while something you asked for loads. */
export default function WorkingLight() {
  const working = useSyncExternalStore(subscribeWorking, isWorking, () => false);
  const [shown, setShown] = useState(false);
  const [needsIcon, setNeedsIcon] = useState(false);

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
    const timer = setTimeout(() => {
      setNeedsIcon(!iconOnPage());
      setShown(true);
    }, SHOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [working]);

  useEffect(() => {
    if (!shown) return undefined;
    document.documentElement.setAttribute("data-working", "true");
    // Pages swap while they load, and the top bar with them.
    const look = setInterval(() => setNeedsIcon(!iconOnPage()), SHOW_AFTER_MS);
    return () => {
      clearInterval(look);
      document.documentElement.removeAttribute("data-working");
    };
  }, [shown]);

  if (!shown) return null;
  // The icon is decoration to a screen reader, so the wait is said here.
  return (
    <div
      className={needsIcon ? "working-light" : "visually-hidden"}
      role="progressbar"
      aria-label="Loading"
      data-testid="working-light"
    >
      {needsIcon ? <BrandLamp pulse="idle" /> : null}
    </div>
  );
}
