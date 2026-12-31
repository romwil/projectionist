type InlineBusyProps = {
  label: string;
  usually?: string;
  testId?: string;
};

/** The only small spinner: a control that is working. */
export default function InlineBusy({ label, usually, testId = "states-inline-busy" }: InlineBusyProps) {
  return (
    <span className="pj-busy" data-testid={testId} role="status">
      <span className="pj-busy-mark" aria-hidden="true" />
      <span>{label}</span>
      {usually ? <span className="pj-busy-usually">{usually}</span> : null}
    </span>
  );
}
