type RequestRulesHintProps = {
  remainingCopy?: string;
  ownerName?: string;
  heldTitles?: string[];
};

export default function RequestRulesHint({
  remainingCopy,
  ownerName,
  heldTitles,
}: RequestRulesHintProps) {
  const held = (heldTitles || []).filter(Boolean);
  if (!remainingCopy && held.length === 0) return null;
  const who = String(ownerName || "the owner").trim() || "the owner";
  return (
    <>
      {remainingCopy ? (
        <p className="rr-remaining" data-testid="request-remaining" role="status">
          {remainingCopy}
        </p>
      ) : null}
      {held.map((title) => (
        <p
          key={title}
          className="rr-waiting"
          data-testid="request-waiting"
          role="status"
        >
          Waiting for {who}: {title}
        </p>
      ))}
    </>
  );
}
