import { useId } from "react";
import { createPortal } from "react-dom";
import { Link, type To } from "react-router-dom";
import { useAnchoredPopover } from "../hooks/useAnchoredPopover";
import { placeTitleCtaMoreMenu } from "../lib/titleCta.js";

/** The arrow beside Resume: one choice, "Play from start". Shown only when there is a place to go back to. */
export default function PlayFromStart({
  to,
  className,
  onPlayClick,
}: {
  to: To | null | undefined;
  /** The button style of the Resume button it sits beside. */
  className: string;
  onPlayClick?: () => void;
}) {
  const menuId = useId();
  const { open, setOpen, rootRef, popoverRef, popoverStyle } = useAnchoredPopover({
    closeOnEscape: true,
    placement: placeTitleCtaMoreMenu,
  });
  if (!to) return null;
  return (
    <div className="play-from-start" ref={rootRef}>
      <button
        type="button"
        className={`${className} play-from-start-btn`}
        aria-label="More ways to play"
        title="More ways to play"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        data-testid="play-from-start-toggle"
        onClick={() => setOpen((value) => !value)}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          expand_more
        </span>
      </button>
      {open && typeof document !== "undefined"
        ? createPortal(
            <div
              id={menuId}
              className="title-detail-cta-menu title-detail-cta-menu--portal"
              ref={popoverRef}
              role="menu"
              style={popoverStyle || { visibility: "hidden" }}
            >
              <Link
                to={to}
                role="menuitem"
                className="title-detail-cta-menu-item"
                data-testid="play-from-start"
                onClick={() => {
                  setOpen(false);
                  onPlayClick?.();
                }}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  replay
                </span>
                Play from start
              </Link>
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
