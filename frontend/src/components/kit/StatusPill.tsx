/** A status pill from the Settings and Admin kit (design/specs/settings-admin.md). */
export type StatusTone = "ok" | "warn" | "err" | "mut";

export default function StatusPill({
  tone = "mut",
  children,
  testId,
}: {
  tone?: StatusTone;
  children: React.ReactNode;
  testId?: string;
}) {
  return (
    <span className={`kit-pill kit-pill--${tone}`} data-testid={testId} data-tone={tone}>
      <span className="kit-pill-dot" aria-hidden="true" />
      {children}
    </span>
  );
}
