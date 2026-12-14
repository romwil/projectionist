import { useCallback } from "react";
import type { ChatMessage } from "../api/types";
import { extractMessageText, isMessageTruncated } from "../lib/curatorPanel";
import { GENERIC_CURATOR_NAME } from "../lib/curatorName";
import { toast } from "../lib/toast";
import ShareActionMenu from "./ShareActionMenu";

type CuratorReplyActionsProps = {
  message: ChatMessage;
  sessionId?: string;
  curatorName?: string;
  /** Offer Save / Share / Export (off in the compact player panel). */
  allowSave?: boolean;
  /** Called with the Continue prompt when a cut-off reply's Continue is tapped. */
  onContinue?: () => void;
  disabled?: boolean;
  className?: string;
};

/**
 * Copy, Save / Share and Continue under a finished Curator reply.
 * Restores what the classic chat thread offered before 1.50.0.
 */
export default function CuratorReplyActions({
  message,
  sessionId,
  curatorName = GENERIC_CURATOR_NAME,
  allowSave = true,
  onContinue,
  disabled = false,
  className = "",
}: CuratorReplyActionsProps) {
  const truncated = isMessageTruncated(message);

  const handleCopy = useCallback(async () => {
    const text = extractMessageText(message);
    if (!text) return;
    try {
      await navigator.clipboard?.writeText(text);
      toast({
        id: "curator-reply-copy",
        text: "Copied",
        tone: "info",
        testId: "curator-reply-copied",
      });
    } catch {
      toast({ id: "curator-reply-copy", text: "Could not copy.", tone: "error" });
    }
  }, [message]);

  return (
    <div
      className={`curator-reply-actions ${className}`.trim()}
      data-testid="curator-reply-actions"
    >
      {truncated ? (
        <p className="curator-reply-cut" data-testid="curator-reply-truncated">
          This answer was cut short.
          {onContinue ? (
            <button
              type="button"
              className="curator-reply-continue"
              data-testid="curator-reply-continue"
              disabled={disabled}
              onClick={onContinue}
            >
              Continue
            </button>
          ) : null}
        </p>
      ) : null}
      <div className="curator-reply-buttons">
        <button
          type="button"
          className="curator-reply-btn"
          aria-label="Copy reply"
          data-tooltip="Copy"
          data-testid="curator-reply-copy"
          onClick={() => void handleCopy()}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            content_copy
          </span>
        </button>
        {allowSave && message.id ? (
          <ShareActionMenu
            content={{ blocks: message.blocks }}
            name={`${curatorName} response`}
            sourceSessionId={sessionId}
            sourceMessageId={String(message.id)}
            label="Save, share, print, or export"
          />
        ) : null}
      </div>
    </div>
  );
}
