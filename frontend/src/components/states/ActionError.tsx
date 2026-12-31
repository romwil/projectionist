type ActionErrorProps = {
  message: string;
  testId?: string;
};

/** Sits under the control that failed. The control itself returns to its last saved value. */
export default function ActionError({ message, testId = "states-action-error" }: ActionErrorProps) {
  if (!message) return null;
  return (
    <p className="pj-action" role="alert" data-testid={testId}>
      {message}
    </p>
  );
}
