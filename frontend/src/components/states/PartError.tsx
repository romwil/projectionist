import { useState } from "react";
import { ownerSeesDetails } from "../../lib/statesKit";
import Button from "../Button";

type PartErrorProps = {
  cause: string;
  onRetry?: () => void;
  isOwner?: boolean;
  requestId?: string;
  occurredAt?: string;
  testId?: string;
  retryTestId?: string;
};

export default function PartError({
  cause,
  onRetry,
  isOwner = false,
  requestId,
  occurredAt,
  testId = "states-part-error",
  retryTestId,
}: PartErrorProps) {
  const [open, setOpen] = useState(false);
  const showDetails = ownerSeesDetails(isOwner) && Boolean(requestId || occurredAt);
  return (
    <div className="pj-part" role="alert" data-testid={testId}>
      <p className="pj-part-cause">{cause}</p>
      {onRetry ? (
        <Button variant="secondary" size="sm" data-testid={retryTestId || `${testId}-retry`} onClick={onRetry}>
          Try again
        </Button>
      ) : null}
      {showDetails ? (
        <button
          type="button"
          className="pj-part-details-toggle"
          data-testid={`${testId}-details`}
          onClick={() => setOpen((value) => !value)}
        >
          Details
        </button>
      ) : null}
      {showDetails && open ? (
        <p className="pj-part-details" data-testid={`${testId}-details-body`}>
          {requestId ? `Request ${requestId}` : null}
          {requestId && occurredAt ? " · " : null}
          {occurredAt || null}
        </p>
      ) : null}
    </div>
  );
}
