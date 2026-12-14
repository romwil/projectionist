import { useEffect, useSyncExternalStore, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import {
  dismissToast,
  getToasts,
  subscribeToasts,
  toastDuration,
  type ToastItem,
} from "../lib/toast";

function Toast({ item }: { item: ToastItem }) {
  const duration = toastDuration(item);
  useEffect(() => {
    if (duration == null) return undefined;
    const timer = window.setTimeout(() => dismissToast(item.id, { closed: true }), duration);
    return () => window.clearTimeout(timer);
  }, [item, duration]);

  return (
    <div
      className={`toast toast--${item.tone}`}
      role={item.tone === "error" ? "alert" : "status"}
      data-testid={item.testId || "toast"}
    >
      <span className="material-symbols-outlined toast-icon" aria-hidden="true">
        {item.icon}
      </span>
      <span className="toast-text">{item.text}</span>
      {item.actionLabel && item.onAction ? (
        <button
          type="button"
          className="toast-action"
          data-testid={item.actionTestId}
          onClick={() => {
            dismissToast(item.id);
            item.onAction?.();
          }}
        >
          {item.actionLabel}
        </button>
      ) : null}
      <button
        type="button"
        className="toast-close"
        aria-label="Close"
        data-testid={item.closeTestId}
        onClick={() => dismissToast(item.id, { closed: true })}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          close
        </span>
      </button>
      {duration != null ? (
        <span
          className="toast-timer"
          aria-hidden="true"
          style={{ "--toast-ms": `${duration}ms` } as CSSProperties}
        />
      ) : null}
    </div>
  );
}

/** Bottom-left stack of toasts; mounted once at the app root. */
export default function ToastStack() {
  const items = useSyncExternalStore(subscribeToasts, getToasts, getToasts);
  if (typeof document === "undefined") return null;
  return createPortal(
    <div className="toast-stack" aria-live="polite" data-testid="toast-stack">
      {items.map((item) => (
        <Toast key={item.id} item={item} />
      ))}
    </div>,
    document.body,
  );
}
