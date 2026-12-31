import { useEffect, useState, useSyncExternalStore } from "react";
import { getPersonaUiCopy } from "../api/client";
import { getReducedMotionSnapshot, subscribeReducedMotion } from "../lib/brandMotion";
import { thinkingPhraseAt, thinkingPhrases } from "../lib/memberTouches";

type CuratorThinkingProps = {
  className?: string;
  testId?: string;
};

function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribeReducedMotion, getReducedMotionSnapshot, () => false);
}

export default function CuratorThinking({ className, testId }: CuratorThinkingProps) {
  const [phrases, setPhrases] = useState<string[]>(["Thinking…"]);
  const [index, setIndex] = useState(0);
  const reduce = useReducedMotion();

  useEffect(() => {
    let closed = false;
    getPersonaUiCopy()
      .then((payload) => {
        if (!closed) setPhrases(thinkingPhrases(payload));
      })
      .catch(() => {
        if (!closed) setPhrases(["Thinking…"]);
      });
    return () => {
      closed = true;
    };
  }, []);

  useEffect(() => {
    if (reduce || phrases.length < 2) return undefined;
    const timer = window.setInterval(() => setIndex((value) => value + 1), 2500);
    return () => window.clearInterval(timer);
  }, [phrases, reduce]);

  return (
    <p className={className} data-testid={testId} role="status" aria-live="polite">
      {thinkingPhraseAt(phrases, reduce ? 0 : index)}
    </p>
  );
}
