import { useHouseholdMessages } from "../hooks/useHouseholdMessages";

function formatExpiry(expiresAt: number | null | undefined): string {
  if (typeof expiresAt !== "number" || !Number.isFinite(expiresAt) || expiresAt <= 0) return "";
  const date = new Date(expiresAt * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return `expires ${date.toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
}

/**
 * The household message banner under the top bar (design/boards/system/banner,
 * design/specs/system.md §3, Brand v2). Hairline bar with factual sender and
 * expiry metadata, closed per member.
 */
export default function HouseholdBanner({ enabled = true }: { enabled?: boolean }) {
  const { items, close } = useHouseholdMessages({ enabled });
  const message = items.find((item) => item.banner);
  if (!message) return null;
  const expiry = formatExpiry(message.expires_at);
  return (
    <div
      className="household-banner"
      role="status"
      data-testid="household-banner"
    >
      <span className="material-symbols-outlined household-banner-icon" aria-hidden="true">
        campaign
      </span>
      <p className="household-banner-text">
        <b>From {message.from_name}:</b> {message.body}
      </p>
      {expiry ? (
        <span className="household-banner-meta" data-testid="household-banner-expiry">
          {expiry}
        </span>
      ) : null}
      <button
        type="button"
        className="household-banner-close"
        aria-label="Close this message"
        data-testid="household-banner-close"
        onClick={() => void close(message.id)}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          close
        </span>
      </button>
    </div>
  );
}
