import type { StudioChannel } from "../../../api/liveStudio";
import { channelColour, logoText } from "../../../lib/liveStudio";

/**
 * Auto logo (design/boards/live-studio): logo text + number in Big Shoulders on the
 * channel colour. An uploaded logo (`icon_url`) wins; the auto one is the fallback.
 */
export default function StudioLogo({
  channel,
  size = "md",
  numberOverride,
}: {
  channel: Pick<StudioChannel, "id" | "name" | "number" | "look" | "icon_url">;
  size?: "sm" | "md" | "lg";
  numberOverride?: number;
}) {
  const number = numberOverride ?? channel.number;
  if (channel.icon_url) {
    return (
      <span className={`lst-logo lst-logo--${size} lst-logo--img`} aria-hidden="true">
        <img src={channel.icon_url} alt="" />
      </span>
    );
  }
  return (
    <span
      className={`lst-logo lst-logo--${size}`}
      style={{ background: `var(--pj-src-${channelColour(channel)})` }}
      aria-hidden="true"
    >
      <b>{logoText(channel)}</b>
      <small>{number}</small>
    </span>
  );
}
