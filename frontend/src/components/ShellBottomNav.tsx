import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useCuratorPanel } from "./CuratorPanelProvider";
import { useAuthGate } from "./UserMenu";
import {
  buildPrimaryBottomNavItems,
  isPrimaryNavActive,
  shouldHidePrimaryBottomNav,
} from "../lib/primaryNav.js";
import { isIosSafariUserAgent } from "../lib/theaterPlayer.js";

const COMPOSER_SELECTOR = "[data-testid='composer-input']";

/**
 * The phone bottom bar (below 900px, design/specs/app-shell.md): the top
 * bar's tabs plus "Ask", from the same model. The bell and the account menu
 * stay in the phone top bar. Hidden over the player and while the iOS
 * keyboard would cover it. Wider screens hide it in CSS; this component only
 * handles the route and composer-focus cases CSS can't.
 */
export default function PrimaryBottomNav() {
  const location = useLocation();
  const { open: panelOpen, toggleCuratorPanel } = useCuratorPanel();
  const { role, isOwner, isYouth, multiUserEnabled, authReady, liveChannelsReady, authenticated } =
    useAuthGate({ redirect: false });
  const [composerFocused, setComposerFocused] = useState(false);

  useEffect(() => {
    function syncFocus() {
      const active = document.activeElement;
      setComposerFocused(Boolean(active && active.matches?.(COMPOSER_SELECTOR)));
    }
    syncFocus();
    document.addEventListener("focusin", syncFocus);
    document.addEventListener("focusout", syncFocus);
    return () => {
      document.removeEventListener("focusin", syncFocus);
      document.removeEventListener("focusout", syncFocus);
    };
  }, []);

  if (
    !authReady ||
    !authenticated ||
    shouldHidePrimaryBottomNav({
      pathname: location.pathname,
      composerFocused,
      isIos: isIosSafariUserAgent(typeof navigator !== "undefined" ? navigator.userAgent : ""),
    })
  ) {
    return null;
  }

  const items = buildPrimaryBottomNavItems({
    role,
    isOwner,
    isYouth,
    multiUserEnabled,
    authReady,
    liveChannelsReady,
  });

  return (
    <nav className="primary-bottom-nav" data-testid="primary-bottom-nav" aria-label="Primary">
      {items.map((item) => {
        const active = isPrimaryNavActive(item, location.pathname);
        const ask = item.presentation === "action";
        return (
          <Link
            key={item.id}
            to={item.to}
            className={`primary-bottom-nav-item${active || (ask && panelOpen) ? " is-active" : ""}${ask ? " is-ask" : ""}`}
            data-testid={`bottom-nav-${item.id}`}
            aria-current={active ? "page" : undefined}
            aria-expanded={ask && !active ? panelOpen : undefined}
            onClick={
              ask
                ? (event) => {
                    if (
                      !active &&
                      !event.defaultPrevented &&
                      event.button === 0 &&
                      !event.metaKey &&
                      !event.ctrlKey &&
                      !event.shiftKey &&
                      !event.altKey
                    ) {
                      event.preventDefault();
                      toggleCuratorPanel();
                    }
                  }
                : undefined
            }
          >
            <span className="material-symbols-outlined primary-bottom-nav-icon" aria-hidden="true">
              {item.icon}
            </span>
            <span className="primary-bottom-nav-label">{item.shortLabel || item.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}
