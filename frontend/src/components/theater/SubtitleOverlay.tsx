import { Fragment, useEffect, useState, type ReactNode } from "react";
import { activeCueText, parseSubtitleCueSpans, subtitleLookupTimeSec } from "../../lib/subtitleCues.js";

export type SubtitleCue = {
  start: number;
  end: number;
  text: string;
};

export type SubtitleOverlayProps = {
  cues?: SubtitleCue[] | null;
  getTimeSec?: () => number | null | undefined;
  delaySec?: number;
  testId?: string;
};

// JS helper infers only defaulted keys; lookup uses currentTimeSec + delaySec.
const lookupTimeSec = subtitleLookupTimeSec as (opts?: {
  currentTimeSec?: number | null;
  delaySec?: number;
}) => number;

function renderCueNodes(raw: string): ReactNode {
  const spans = parseSubtitleCueSpans(raw);
  return spans.map((span, idx) => {
    if (span.lineBreak) return <br key={`br-${idx}`} />;
    let node: ReactNode = span.text;
    if (span.underline) node = <u>{node}</u>;
    if (span.italic) node = <em>{node}</em>;
    if (span.bold) node = <strong>{node}</strong>;
    return <Fragment key={idx}>{node}</Fragment>;
  });
}

/**
 * Renders the active cue over the stage. `getTimeSec` returns media seconds
 * already corrected for seek origin (Play) or program elapsed (Live).
 * `delaySec` shifts cues via {@link subtitleLookupTimeSec}.
 */
export default function SubtitleOverlay({
  cues,
  getTimeSec,
  delaySec = 0,
  testId = "subtitle-overlay",
}: SubtitleOverlayProps) {
  const [text, setText] = useState("");

  useEffect(() => {
    if (!cues?.length) return undefined;
    const tick = () => {
      const t = getTimeSec?.();
      const lookup = lookupTimeSec({ currentTimeSec: t, delaySec });
      setText(Number.isFinite(lookup) ? activeCueText(cues, lookup) : "");
    };
    tick();
    const id = setInterval(tick, 200);
    return () => clearInterval(id);
  }, [cues, getTimeSec, delaySec]);

  if (!cues?.length || !text) return null;
  return (
    <div className="subtitle-overlay" data-testid={testId} aria-live="off">
      <span className="subtitle-overlay-text">{renderCueNodes(text)}</span>
    </div>
  );
}
