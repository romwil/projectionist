import { Link } from "react-router-dom";
import { emptyVoice } from "../../lib/statesKit";

type EmptyStateProps = {
  title: string;
  body: string;
  isOwner?: boolean;
  allClear?: boolean;
  actionLabel?: string;
  actionTo?: string;
  onAction?: () => void;
  testId?: string;
  hideWhenIdle?: boolean;
};

export default function EmptyState({
  title,
  body,
  isOwner = false,
  allClear = false,
  actionLabel,
  actionTo,
  onAction,
  testId = "states-empty",
  hideWhenIdle = false,
}: EmptyStateProps) {
  if (hideWhenIdle) return null;
  const voice = emptyVoice(isOwner);
  return (
    <div
      className={`pj-empty pj-empty--${voice}${allClear ? " is-clear" : ""}`}
      data-testid={testId}
    >
      {isOwner && allClear ? <p className="pj-empty-clear">All clear</p> : null}
      <h2 className="pj-empty-title">{title}</h2>
      <p className={voice === "member" ? "pj-empty-voice" : "pj-empty-facts"}>{body}</p>
      {actionLabel && actionTo ? (
        <Link to={actionTo} className="btn btn-secondary btn-sm" data-testid={`${testId}-action`}>
          {actionLabel}
        </Link>
      ) : null}
      {actionLabel && onAction && !actionTo ? (
        <button type="button" className="btn btn-secondary btn-sm" data-testid={`${testId}-action`} onClick={onAction}>
          {actionLabel}
        </button>
      ) : null}
    </div>
  );
}
