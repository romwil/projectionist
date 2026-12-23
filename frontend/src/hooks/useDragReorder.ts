import { useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import { moveId } from "../lib/liveStudio";

const LONG_PRESS_MS = 350;
const INTERACTIVE = "button, input, select, textarea, label, a, [data-drag-ignore]";

/**
 * Reorder a vertical list by dragging a handle (mouse/pen), pressing and holding a row (touch),
 * or arrow keys on the handle. Rows reorder live under the pointer; `onCommit` gets the new order
 * once, on release.
 */
export default function useDragReorder({
  ids,
  onCommit,
}: {
  ids: string[];
  onCommit: (next: string[], movedId: string) => void;
}) {
  const [order, setOrder] = useState<string[] | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const rows = useRef(new Map<string, HTMLElement>());
  const moved = useRef(false);
  const press = useRef<number | null>(null);

  function indexAt(clientY: number, list: string[]): number {
    for (let i = 0; i < list.length; i += 1) {
      const el = rows.current.get(list[i]);
      if (!el) continue;
      const rect = el.getBoundingClientRect();
      if (clientY < rect.top + rect.height / 2) return i;
    }
    return list.length - 1;
  }

  function start(id: string, target: Element, pointerId: number) {
    moved.current = false;
    setDragId(id);
    setOrder(ids.slice());
    try {
      (target as HTMLElement).setPointerCapture?.(pointerId);
    } catch {
      /* capture is a nicety */
    }
  }

  function cancelPress() {
    if (press.current != null) {
      window.clearTimeout(press.current);
      press.current = null;
    }
  }

  function end() {
    cancelPress();
    if (!dragId || !order) return;
    const next = order;
    const id = dragId;
    setDragId(null);
    setOrder(null);
    if (moved.current && next.join() !== ids.join()) onCommit(next, id);
  }

  return {
    order: order ?? ids,
    dragging: order != null,
    dragId,
    /** True once if the last pointer gesture was a drag (so the row's click is ignored). */
    consumeDrag(): boolean {
      const was = moved.current;
      moved.current = false;
      return was;
    },
    handleProps(id: string) {
      return {
        onPointerDown(event: ReactPointerEvent) {
          if (event.button !== 0) return;
          event.preventDefault();
          event.stopPropagation();
          start(id, event.currentTarget, event.pointerId);
        },
        onKeyDown(event: ReactKeyboardEvent) {
          const from = ids.indexOf(id);
          const to =
            event.key === "ArrowUp" ? from - 1 : event.key === "ArrowDown" ? from + 1 : from;
          if (to === from) return;
          event.preventDefault();
          if (to < 0 || to >= ids.length) return;
          onCommit(moveId(ids, from, to), id);
        },
      };
    },
    rowProps(id: string) {
      return {
        ref(el: HTMLElement | null) {
          if (el) rows.current.set(id, el);
          else rows.current.delete(id);
        },
        onPointerDown(event: ReactPointerEvent) {
          if (event.pointerType !== "touch") return;
          if ((event.target as HTMLElement).closest(INTERACTIVE)) return;
          const target = event.currentTarget;
          const pointerId = event.pointerId;
          press.current = window.setTimeout(() => {
            press.current = null;
            start(id, target, pointerId);
            navigator.vibrate?.(10);
          }, LONG_PRESS_MS);
        },
        onPointerLeave: cancelPress,
      };
    },
    containerProps: {
      onPointerMove(event: ReactPointerEvent) {
        if (!dragId || !order) {
          cancelPress();
          return;
        }
        event.preventDefault();
        const from = order.indexOf(dragId);
        const to = indexAt(event.clientY, order);
        if (from !== to) {
          moved.current = true;
          setOrder(moveId(order, from, to));
        }
      },
      onPointerUp: end,
      onPointerCancel: end,
    },
  };
}
