/**
 * Freeze everything that moves, so two runs of the visual baseline match pixel for pixel.
 *
 * Import this module FIRST in the visual spec. The shared API mocks compute timestamps
 * from `Date.now()` when they load and when they answer, so the Node clock is fixed
 * before they are imported. The page gets the same instant, a seeded `Math.random`,
 * and no animations or transitions.
 */
import type { Page } from "@playwright/test";

/** A weekday evening in June: primetime on the Live guide, no holiday on Explore. */
export const FROZEN_ISO = "2026-06-16T00:30:00.000Z";
export const FROZEN_MS = Date.parse(FROZEN_ISO);
export const FROZEN_TIMEZONE = "America/New_York";

const RealDate = Date;
class FrozenDate extends RealDate {
  constructor(...args: unknown[]) {
    if (args.length === 0) {
      super(FROZEN_MS);
    } else {
      // @ts-expect-error forwarding the original Date overloads
      super(...args);
    }
  }
  static now() {
    return FROZEN_MS;
  }
}
globalThis.Date = FrozenDate as DateConstructor;

const FREEZE_CSS = `
*, *::before, *::after {
  animation-duration: 0s !important;
  animation-delay: 0s !important;
  animation-iteration-count: 1 !important;
  transition-duration: 0s !important;
  transition-delay: 0s !important;
  caret-color: transparent !important;
  scroll-behavior: auto !important;
}
video { visibility: hidden !important; }
* { scrollbar-width: none !important; }
::-webkit-scrollbar { display: none !important; }
`;

/** Back to the top, with nothing focused, so sticky chrome sits where a visitor first sees it. */
export async function resetViewport(page: Page): Promise<void> {
  await page.evaluate(() => {
    (document.activeElement as HTMLElement | null)?.blur?.();
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("*"))) {
      if (el.scrollTop || el.scrollLeft) el.scrollTo({ top: 0, left: 0, behavior: "instant" });
    }
  });
}

/** Seeded Math.random, a fixed clock, and no motion. Call before the first navigation. */
export async function freezePage(page: Page): Promise<void> {
  await page.clock.setFixedTime(FROZEN_MS);
  await page.addInitScript((css: string) => {
    let seed = 0x5eed1234;
    Math.random = () => {
      seed = (seed + 0x6d2b79f5) | 0;
      let t = seed;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    // Smooth scrolls finish at a time that varies; make every scroll instant.
    const scrollIntoView = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (arg?: boolean | ScrollIntoViewOptions) {
      return scrollIntoView.call(this, typeof arg === "object" ? { ...arg, behavior: "instant" } : arg);
    };
    const install = () => {
      const style = document.createElement("style");
      style.setAttribute("data-visual-freeze", "");
      style.textContent = css;
      document.head.appendChild(style);
    };
    if (document.head) install();
    else document.addEventListener("DOMContentLoaded", install, { once: true });
  }, FREEZE_CSS);
}
