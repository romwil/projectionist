import { useHouseholdMessages } from "../hooks/useHouseholdMessages";

/**
 * The household message banner under the top bar (design/boards/system/banner,
 * design/specs/system.md §3): accent-tinted, "From Will:", closed per member.
 * Shows the newest live message that still has its banner.
 */
export default function HouseholdBanner({ enabled = true }: { enabled?: boolean }) {
  const { items, close } = useHouseholdMessages({ enabled });
  const message = items.find((item) => item.banner);
  if (!message) return null;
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
