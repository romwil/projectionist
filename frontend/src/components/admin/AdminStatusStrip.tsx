/** One-line status at the top of an Admin sub-page. */
export default function AdminStatusStrip({
  children,
  testId,
}: {
  children: string;
  testId: string;
}) {
  return (
    <p className="admin-status-strip" data-testid={testId}>
      {children}
    </p>
  );
}
