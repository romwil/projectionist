import { useCallback, useEffect, useRef } from "react";
import type {
  FocusEvent as ReactFocusEvent,
  KeyboardEvent as ReactKeyboardEvent,
  MouseEvent as ReactMouseEvent,
  PointerEvent as ReactPointerEvent,
} from "react";
import {
  createHoldRepeat,
  stepSubtitleDelay,
  SUBTITLE_DELAY_HOLD_DELAY_MS,
  SUBTITLE_DELAY_HOLD_INTERVAL_MS,
} from "../../lib/subtitleCues.js";

type DelayChange = (value: number) => void;

/**
 * Hold-to-repeat binding for subtitle timing − / + buttons.
 *
 * Pointer down applies one step immediately, waits 400 ms, then repeats every 80 ms
 * until pointerup / pointercancel / pointerleave / blur (or unmount / panel close).
 * Keyboard Enter / Space triggers a single clean step without TheaterPlayer stealing Space.
 */
export function useHoldRepeatDelay(
  delaySec: number,
  onDelayChange?: DelayChange,
  enabled = true,
  stepFn: (current: number, delta: number) => number = stepSubtitleDelay,
) {
  const delayRef = useRef(delaySec);
  const onChangeRef = useRef(onDelayChange);
  const stepFnRef = useRef(stepFn);
  const controllerRef = useRef<ReturnType<typeof createHoldRepeat> | null>(null);
  const activeTargetRef = useRef<EventTarget | null>(null);
  const pointerHandledTargetRef = useRef<EventTarget | null>(null);
  const pointerResetTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    delayRef.current = delaySec;
    onChangeRef.current = onDelayChange;
    stepFnRef.current = stepFn;
  }, [delaySec, onDelayChange, stepFn]);

  const clearPointerReset = useCallback(() => {
    if (pointerResetTimerRef.current != null) {
      clearTimeout(pointerResetTimerRef.current);
      pointerResetTimerRef.current = null;
    }
  }, []);

  const schedulePointerReset = useCallback(
    (target: EventTarget) => {
      clearPointerReset();
      pointerResetTimerRef.current = setTimeout(() => {
        pointerResetTimerRef.current = null;
        if (pointerHandledTargetRef.current === target) {
          pointerHandledTargetRef.current = null;
        }
      }, 0);
    },
    [clearPointerReset],
  );

  const stopHoldOnly = useCallback(() => {
    controllerRef.current?.stop();
    controllerRef.current = null;
    activeTargetRef.current = null;
  }, []);

  const stopAll = useCallback(() => {
    stopHoldOnly();
    clearPointerReset();
    pointerHandledTargetRef.current = null;
  }, [clearPointerReset, stopHoldOnly]);

  useEffect(() => {
    if (!enabled) stopAll();
  }, [enabled, stopAll]);

  useEffect(() => {
    return () => {
      stopAll();
    };
  }, [stopAll]);

  const applyStep = useCallback((delta: number) => {
    const next = stepFnRef.current(delayRef.current, delta);
    delayRef.current = next;
    onChangeRef.current?.(next);
  }, []);

  const bindStepButton = useCallback(
    (delta: number) => ({
      onPointerDown: (event: ReactPointerEvent<HTMLButtonElement>) => {
        if (event.pointerType === "mouse" && event.button !== 0) return;
        const target = event.currentTarget;
        clearPointerReset();
        stopHoldOnly();
        pointerHandledTargetRef.current = target;
        activeTargetRef.current = target;
        const hold = createHoldRepeat({
          delayMs: SUBTITLE_DELAY_HOLD_DELAY_MS,
          intervalMs: SUBTITLE_DELAY_HOLD_INTERVAL_MS,
          onStep: () => applyStep(delta),
        });
        controllerRef.current = hold;
        hold.start();
      },
      onPointerUp: (event: ReactPointerEvent<HTMLButtonElement>) => {
        if (activeTargetRef.current === event.currentTarget) {
          stopHoldOnly();
        }
        schedulePointerReset(event.currentTarget);
      },
      onPointerCancel: (event: ReactPointerEvent<HTMLButtonElement>) => {
        if (activeTargetRef.current === event.currentTarget) {
          stopHoldOnly();
        }
        schedulePointerReset(event.currentTarget);
      },
      onPointerLeave: (event: ReactPointerEvent<HTMLButtonElement>) => {
        if (activeTargetRef.current === event.currentTarget) {
          stopHoldOnly();
        }
        schedulePointerReset(event.currentTarget);
      },
      onBlur: (event: ReactFocusEvent<HTMLButtonElement>) => {
        if (activeTargetRef.current === event.currentTarget) {
          stopHoldOnly();
        }
      },
      onKeyDown: (event: ReactKeyboardEvent<HTMLButtonElement>) => {
        if (event.key === " " || event.key === "Enter") {
          event.stopPropagation();
        }
      },
      onClick: (event: ReactMouseEvent<HTMLButtonElement>) => {
        if (pointerHandledTargetRef.current === event.currentTarget) {
          clearPointerReset();
          pointerHandledTargetRef.current = null;
          return;
        }
        applyStep(delta);
      },
    }),
    [applyStep, clearPointerReset, schedulePointerReset, stopHoldOnly],
  );

  return { bindStepButton, stopHold: stopAll };
}
