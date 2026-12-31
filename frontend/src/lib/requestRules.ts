/** Member copy for household request rules. */

export function remainingCopy(allowance: {
  owner?: boolean;
  limit?: number;
  remaining?: number | null;
} | null | undefined) {
  if (!allowance || allowance.owner) return "";
  const limit = Number(allowance.limit || 0);
  if (limit <= 0 || allowance.remaining == null) return "";
  return `${Number(allowance.remaining)} of ${limit} left this month`;
}

export function waitingLabel(ownerName?: string) {
  const who = String(ownerName || "the owner").trim() || "the owner";
  return `Waiting for ${who}`;
}

export function titleIsHeld(title: string | undefined, heldTitles: string[] | undefined) {
  const want = String(title || "")
    .trim()
    .toLowerCase();
  if (!want) return false;
  return (heldTitles || []).some(
    (row) =>
      String(row || "")
        .trim()
        .toLowerCase() === want,
  );
}

export function seerrConfirmCopy(
  confirm: {
    held?: boolean;
    waiting_for?: string;
    result?: { held?: boolean; waiting_for?: string; title?: string };
  } | null | undefined,
  title: string,
) {
  const held = Boolean(confirm?.held || confirm?.result?.held);
  if (held) {
    const who = String(confirm?.waiting_for || confirm?.result?.waiting_for || "the owner").trim() || "the owner";
    return {
      held: true,
      label: `Waiting for ${who}`,
      notice: `Waiting for ${who} to answer the request for “${title}”.`,
    };
  }
  return {
    held: false,
    label: "Requested · waiting",
    notice: `Requested “${title}” in Seerr.`,
  };
}
