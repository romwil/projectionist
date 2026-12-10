import { Link } from "react-router-dom";
import { useCuratorPanel } from "../CuratorPanelProvider";
import {
  contrastInkForHex,
  normalizeCurator,
  splitReasonHighlight,
  type CuratorIdentity,
  type TitleReason,
} from "../../lib/titleDetailNew";

export interface CuratorWhyCardProps {
  curator?: Partial<CuratorIdentity> | null;
  reason?: TitleReason | null;
  title?: string;
  /** Subtitle after curator name, e.g. "why I picked this for you" */
  eyebrow?: string;
  /** Optional override for the Chat prompt link */
  askHref?: string;
  /** Optional className for Explore or other host surfaces */
  className?: string;
  testId?: string;
}

/**
 * Reusable Curator "why I picked this for you" card.
 * Hidden whenever there is no specific reason — never shows a generic fallback.
 */
export default function CuratorWhyCard({
  curator,
  reason,
  title,
  eyebrow = "why I picked this for you",
  askHref,
  className = "",
  testId = "td-curator-card",
}: CuratorWhyCardProps) {
  const { openCuratorPanel } = useCuratorPanel();
  const sentence = String(reason?.sentence || "").trim();
  if (!sentence) return null;

  const identity = normalizeCurator(curator);
  const segments = splitReasonHighlight(sentence, reason?.seed_title);
  const prompt = title
    ? `Tell me more about why you recommended ${title}.`
    : "Tell me more about this recommendation.";
  const chatTo = askHref || `/chat?prefill=${encodeURIComponent(prompt)}`;

  return (
    <section
      className={`td-curator-card ${className}`.trim()}
      aria-label={`${identity.name}, ${eyebrow}`}
      data-testid={testId}
    >
      <div className="td-curator-rule" aria-hidden="true" />
      <div className="td-curator-body">
        <div className="td-curator-head">
          <span
            className="td-curator-monogram"
            style={{
              ["--td-curator-accent" as string]: identity.accent,
              color: contrastInkForHex(identity.accent),
            }}
            aria-hidden="true"
          >
            {identity.initial}
          </span>
          <p className="td-curator-byline">
            <strong className="td-curator-name">{identity.name}</strong>
            <span className="td-curator-sep" aria-hidden="true">
              {" "}
              ·{" "}
            </span>
            <span className="td-curator-eyebrow">{eyebrow}</span>
          </p>
        </div>

        <p className="td-curator-sentence">
          {segments.map((seg, idx) =>
            seg.isSeed ? (
              <span key={idx} className="td-curator-seed">
                {seg.text}
              </span>
            ) : (
              <span key={idx}>{seg.text}</span>
            ),
          )}
        </p>

        <div className="td-curator-footer">
          <Link
            className="td-curator-ask"
            to={chatTo}
            data-testid={`${testId}-ask`}
            onClick={(event) => {
              if (
                !event.defaultPrevented &&
                event.button === 0 &&
                !event.metaKey &&
                !event.ctrlKey &&
                !event.shiftKey &&
                !event.altKey
              ) {
                event.preventDefault();
                openCuratorPanel({ prefill: prompt });
              }
            }}
          >
            <span>Ask {identity.name} more</span>
            <span className="material-symbols-outlined td-icon-sm" aria-hidden="true">
              chevron_right
            </span>
          </Link>
        </div>
      </div>
    </section>
  );
}
