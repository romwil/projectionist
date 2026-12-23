import { Link } from "react-router-dom";
import { useFocusTrap } from "../hooks/useFocusTrap";
import { plainChangelogText } from "../lib/releaseNotes.js";
import ProjectorIllustration from "./brand/ProjectorIllustration";

const DEFAULT_ITEM_ICON = "auto_awesome";
const MAX_ITEMS = 3;

type WhatsNewItem = {
  icon: string;
  title: string;
  description: string;
};

/** Props for WhatsNewModal. `any` = API/handler bags until Wave 4 client generics. */
type WhatsNewModalProps = {
  open?: boolean;
  version?: any;
  release?: any;
  onDismiss?: (...args: any[]) => void;
  onReadFull?: (...args: any[]) => void;
};

function parseHighlightItem(raw: unknown): WhatsNewItem | null {
  if (raw && typeof raw === "object") {
    const entry = raw as Record<string, unknown>;
    const title = plainChangelogText(entry.title ?? entry.name ?? "");
    const description = plainChangelogText(entry.description ?? entry.body ?? entry.text ?? "");
    const icon =
      typeof entry.icon === "string" && entry.icon.trim() ? entry.icon.trim() : DEFAULT_ITEM_ICON;
    if (!title && !description) return null;
    return {
      icon,
      title: title || description,
      description: title ? description : "",
    };
  }

  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;

  const boldLead = trimmed.match(/^\*\*(.+?)\*\*(?:\s*(.*))?$/);
  if (boldLead) {
    const title = plainChangelogText(boldLead[1])
      .replace(/[.:;—–-]+\s*$/, "")
      .trim();
    const description = plainChangelogText(boldLead[2] || "")
      .replace(/^[,:;—–-]+\s*/, "")
      .trim();
    if (title) {
      return { icon: DEFAULT_ITEM_ICON, title, description };
    }
  }

  const plain = plainChangelogText(trimmed);
  if (!plain) return null;
  const splitLead = plain.match(/^([^.:—–]{4,80}?)(?:\s+[—–]\s+|:\s+)(.+)$/);
  if (splitLead) {
    return {
      icon: DEFAULT_ITEM_ICON,
      title: splitLead[1].trim(),
      description: splitLead[2].trim(),
    };
  }
  return { icon: DEFAULT_ITEM_ICON, title: plain, description: "" };
}

function extractReleaseItems(release: any): WhatsNewItem[] {
  if (!release || typeof release !== "object") return [];
  const candidates: unknown[] = [];

  if (Array.isArray(release.items) && release.items.length > 0) {
    candidates.push(...release.items);
  } else if (Array.isArray(release.highlights) && release.highlights.length > 0) {
    candidates.push(...release.highlights);
  } else if (Array.isArray(release.sections)) {
    for (const section of release.sections) {
      const heading = String(section?.title || "")
        .trim()
        .toLowerCase();
      if (heading === "verification") continue;
      if (Array.isArray(section?.bullets)) {
        candidates.push(...section.bullets);
      }
    }
  }

  const items: WhatsNewItem[] = [];
  for (const entry of candidates) {
    const parsed = parseHighlightItem(entry);
    if (parsed) items.push(parsed);
    if (items.length >= MAX_ITEMS) break;
  }
  return items;
}

function extractHeadline(release: any, version: unknown): string {
  const candidate = release?.headline || release?.title || release?.summary || "";
  const cleaned = plainChangelogText(candidate);
  if (cleaned) return cleaned;
  return `What’s new in ${version}`;
}

export default function WhatsNewModal({
  open,
  version,
  release,
  onDismiss,
  onReadFull,
}: WhatsNewModalProps) {
  // A11Y-009: focus moves in on open, Tab cycles inside, Escape closes, and
  // focus returns to the trigger that opened the modal.
  const dialogRef = useFocusTrap<HTMLDivElement>({
    open: Boolean(open && version),
    onClose: onDismiss,
  });

  if (!open || !version) return null;

  const items = extractReleaseItems(release);
  const headline = extractHeadline(release, version);

  return (
    <div
      className="whats-new-backdrop"
      data-testid="whats-new-modal"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) onDismiss?.();
      }}
    >
      <div
        ref={dialogRef}
        tabIndex={-1}
        className="whats-new-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="whats-new-title"
      >
        <div className="whats-new-art">
          <ProjectorIllustration width={207} className="whats-new-illustration" />
          <button
            type="button"
            className="whats-new-close"
            onClick={onDismiss}
            aria-label="Close"
            data-testid="whats-new-close"
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>

        <div className="whats-new-body">
          <p className="whats-new-kicker">
            <span>What’s new</span>
            <span className="whats-new-version" data-testid="whats-new-version">
              {version}
            </span>
          </p>
          <h2 id="whats-new-title" className="whats-new-title">
            {headline}
          </h2>

          {items.length > 0 ? (
            <ul className="whats-new-items" data-testid="whats-new-notes">
              {items.map((item) => (
                <li key={`${item.title}-${item.description}`} className="whats-new-item">
                  <span
                    className="material-symbols-outlined whats-new-item-icon"
                    aria-hidden="true"
                  >
                    {item.icon}
                  </span>
                  <div className="whats-new-item-copy">
                    <strong className="whats-new-item-name">{item.title}</strong>
                    {item.description ? (
                      <span className="whats-new-item-desc">{item.description}</span>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <p className="whats-new-fallback" data-testid="whats-new-fallback">
              Projectionist {version} is ready. Open About for the full release history.
            </p>
          )}

          <div className="whats-new-actions">
            <Link
              to="/about#release-notes"
              className="whats-new-read-full"
              data-testid="whats-new-read-full"
              onClick={onReadFull}
            >
              Read full notes
            </Link>
            <button
              type="button"
              className="whats-new-got-it"
              data-testid="whats-new-got-it"
              onClick={onDismiss}
            >
              Got it
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
