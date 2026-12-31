import { useEffect } from "react";
import { getReducedMotionSnapshot, subscribeReducedMotion } from "../../lib/brandMotion";

function enterSection(
  section: HTMLElement,
  reduced: boolean,
  observer: IntersectionObserver | null,
) {
  if (reduced) {
    section.classList.add("is-entered");
    return;
  }
  observer?.observe(section);
}

/** Rails rise once per visit; Continue bars fill on first view. */
export default function ExplorePageMotion() {
  useEffect(() => {
    const root = document.querySelector(".ex-root");
    if (!root) return undefined;
    const reduced = getReducedMotionSnapshot();
    const observer = reduced
      ? null
      : new IntersectionObserver(
          (entries) => {
            for (const entry of entries) {
              if (!entry.isIntersecting) continue;
              entry.target.classList.add("is-entered");
              observer?.unobserve(entry.target);
            }
          },
          { threshold: 0.18 },
        );
    const inView = (section: HTMLElement) => {
      const rect = section.getBoundingClientRect();
      return rect.bottom > 0 && rect.top < window.innerHeight;
    };
    const watch = () => {
      root.querySelectorAll<HTMLElement>(".ex-section").forEach((section) => {
        if (section.classList.contains("is-entered")) return;
        if (getReducedMotionSnapshot() || inView(section)) {
          section.classList.add("is-entered");
          return;
        }
        enterSection(section, false, observer);
      });
    };
    watch();
    root.classList.add("is-motion-ready");
    const mutations = new MutationObserver(watch);
    mutations.observe(root, { childList: true, subtree: true });
    const unsubscribe = subscribeReducedMotion(() => {
      if (!getReducedMotionSnapshot()) return;
      root
        .querySelectorAll<HTMLElement>(".ex-section")
        .forEach((section) => section.classList.add("is-entered"));
    });
    return () => {
      observer?.disconnect();
      mutations.disconnect();
      unsubscribe();
      root.classList.remove("is-motion-ready");
    };
  }, []);

  return null;
}
