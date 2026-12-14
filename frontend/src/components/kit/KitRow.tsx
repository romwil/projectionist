/** One row in a kit card: a title, an optional description, and its control. */
export default function KitRow({
  title,
  description,
  children,
  testId,
}: {
  title: React.ReactNode;
  description?: React.ReactNode;
  children?: React.ReactNode;
  testId?: string;
}) {
  return (
    <div className="kit-row" data-testid={testId}>
      <div className="kit-row-copy">
        <p className="kit-row-title">{title}</p>
        {description ? <p className="kit-row-desc">{description}</p> : null}
      </div>
      {children}
    </div>
  );
}
