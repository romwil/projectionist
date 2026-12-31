import { useState } from "react";
import { askYouthTitle } from "../api/client";
import { peekAuthSnapshot } from "../lib/authGate.js";

export function youthOwnerName(): string {
  const user = (peekAuthSnapshot() as { user?: { youth_owner_name?: string } } | null)?.user;
  const name = String(user?.youth_owner_name || "").trim();
  return name || "the owner";
}

export function YouthLockMark() {
  return (
    <span className="ya-lock-mark" aria-hidden="true">
      Locked
    </span>
  );
}

type YouthAskButtonProps = {
  ratingKey?: string | number | null;
  ownerName?: string;
  className?: string;
};

export default function YouthAskButton({
  ratingKey,
  ownerName = "the owner",
  className = "",
}: YouthAskButtonProps) {
  const [status, setStatus] = useState<"idle" | "asking" | "asked" | "error">("idle");
  const key = String(ratingKey || "").trim();
  const label = ownerName.trim() || "the owner";

  async function ask() {
    if (!key || status === "asking" || status === "asked") return;
    setStatus("asking");
    try {
      await askYouthTitle(key);
      setStatus("asked");
    } catch {
      setStatus("error");
    }
  }

  if (!key) return null;
  if (status === "asked") {
    return (
      <span className={`ya-ask-status ${className}`.trim()} data-testid="youth-ask-sent">
        Asked {label}
      </span>
    );
  }
  return (
    <button
      type="button"
      className={`ya-ask-btn ${className}`.trim()}
      data-testid="youth-ask-button"
      disabled={status === "asking"}
      onClick={(event) => {
        event.preventDefault();
        event.stopPropagation();
        void ask();
      }}
    >
      {status === "error" ? "Try asking again" : `Ask ${label}`}
    </button>
  );
}
