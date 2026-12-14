import { Fragment } from "react";
import { SHORTCUT_GROUPS, type ShortcutGroup } from "../lib/shortcutsKeymap";

type ShortcutsTableProps = {
  groups?: readonly ShortcutGroup[];
  /** Heading level for group titles: "h3" on /help (under h2) or "h3" in the dialog. */
  headingLevel?: "h2" | "h3";
  /** Compact density for the modal dialog. */
  compact?: boolean;
  /** Optional prefix for group data-testid attributes (defaults to group.testId). */
  testIdPrefix?: string;
};

/**
 * Renders keyboard shortcut groups directly from `shortcutsKeymap.ts`
 * so `/help` and the global `?` dialog never drift.
 */
export default function ShortcutsTable({
  groups = SHORTCUT_GROUPS,
  headingLevel = "h3",
  compact = false,
  testIdPrefix,
}: ShortcutsTableProps) {
  const Heading = headingLevel;

  return (
    <div className={compact ? "hp-shortcuts-groups hp-shortcuts-groups--compact" : "hp-shortcuts-groups"}>
      {groups.map((group) => (
        <section
          key={group.id}
          className="hp-shortcut-group"
          data-testid={testIdPrefix ? `${testIdPrefix}-${group.id}` : group.testId}
          aria-labelledby={`${testIdPrefix || "sc"}-group-${group.id}`}
        >
          <Heading
            id={`${testIdPrefix || "sc"}-group-${group.id}`}
            className={compact ? "kh-group-title" : "hp-group-title"}
          >
            {group.title}
          </Heading>
          {!compact && group.summary ? <p className="hp-group-summary">{group.summary}</p> : null}
          <dl className={compact ? "hp-kb hp-kb--compact" : "hp-kb"}>
            {group.entries.map((entry) => (
              <div key={entry.id} className="hp-kb-row">
                <dt className="hp-kb-keys">
                  {entry.keycaps.map((cap, idx) => (
                    <Fragment key={`${entry.id}-${cap}`}>
                      {idx > 0 ? (
                        <span className="hp-kbd-sep" aria-hidden="true">
                          /
                        </span>
                      ) : null}
                      <kbd className="hp-kbd">{cap}</kbd>
                    </Fragment>
                  ))}
                </dt>
                <dd className="hp-kb-desc">{entry.description}</dd>
              </div>
            ))}
          </dl>
        </section>
      ))}
    </div>
  );
}
