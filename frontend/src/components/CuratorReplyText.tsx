import { useEffect, useState, type ComponentProps, type ComponentType } from "react";
import { loadOptional } from "../lib/optionalChunk";
import type MessageText from "./MessageText";

type MessageTextProps = ComponentProps<typeof MessageText>;

let loaded: ComponentType<MessageTextProps> | null = null;

/** The Markdown renderer is a quarter of the app's code, so it stays out of the entry chunk. */
export async function loadMessageText() {
  loaded = (await loadOptional(() => import("./MessageText"))).default;
  return loaded;
}

/**
 * The formatter for curator replies, or null until it has arrived. If it can't
 * be fetched, replies stay plain text and the panel keeps working.
 */
export function useMessageText() {
  const [Formatter, setFormatter] = useState(() => loaded);
  useEffect(() => {
    if (Formatter) return undefined;
    let current = true;
    loadMessageText().then(
      (component) => {
        if (current) setFormatter(() => component);
      },
      () => {},
    );
    return () => {
      current = false;
    };
  }, [Formatter]);
  return Formatter;
}

export default function CuratorReplyText({
  formatter: Formatter,
  ...props
}: MessageTextProps & { formatter: ComponentType<MessageTextProps> | null }) {
  if (Formatter) return <Formatter {...props} markdown />;
  return <div className={`message-text ${props.className || ""}`}>{props.content}</div>;
}
