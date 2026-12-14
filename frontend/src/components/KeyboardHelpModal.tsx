import { useId, type KeyboardEvent } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { useFocusTrap } from "../hooks/useFocusTrap";
import ShortcutsTable from "./ShortcutsTable";

type KeyboardHelpModalProps = {
  open?: boolean;
  onClose?: () => void;
};

/**
 * Global `?` keyboard shortcuts dialog.
 * Styled to the 11g system dialog kit and rendered from the single-source-of-truth
 * `shortcutsKeymap.ts` table via `ShortcutsTable`.
 */
export default function KeyboardHelpModal({ open = false, onClose }: KeyboardHelpModalProps) {
  const titleId = useId();
  const descId = useId();
  const dialogRef = useFocusTrap<HTMLDivElement>({
    open: Boolean(open),
    onClose,
  });

  if (!open || typeof document === "undefined") return null;

  function handlePanelKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    // Keep transport keys (Space/K/arrows) pressed inside the dialog from leaking
    // to a background player listener.
    if (event.key !== "Escape" && event.key !== "Tab") {
      event.stopPropagation();
    }
  }

  return createPortal(
    <div
      className="kh-backdrop"
      data-testid="keyboard-help-modal"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose?.();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="kh-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        onKeyDown={handlePanelKeyDown}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="kh-header">
          <div>
            <h2 id={titleId} className="kh-title">
              Keyboard shortcuts
            </h2>
            <p id={descId} className="kh-subtitle">
              Press <kbd className="hp-kbd">?</kbd> anywhere to open this list, or{" "}
              <kbd className="hp-kbd">Esc</kbd> to close.
            </p>
          </div>
          <button
            type="button"
            className="kh-close"
            onClick={onClose}
            aria-label="Close keyboard shortcuts"
            data-testid="keyboard-help-close"
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </header>

        <div
          className="kh-body"
          tabIndex={0}
          role="region"
          aria-label="Keyboard shortcuts list"
        >
          <ShortcutsTable compact headingLevel="h3" />
        </div>

        <footer className="kh-footer">
          <Link
            to="/help#keyboard-shortcuts"
            className="kh-footer-link"
            data-testid="keyboard-help-guide-link"
            onClick={onClose}
          >
            Open Help &amp; shortcuts
          </Link>
          <span className="kh-footer-sep" aria-hidden="true">
            ·
          </span>
          <Link
            to="/privacy"
            className="kh-footer-link"
            data-testid="keyboard-help-privacy-link"
            onClick={onClose}
          >
            Privacy &amp; your data
          </Link>
        </footer>
      </div>
    </div>,
    document.body,
  );
}
