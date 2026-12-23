/** Crisp inline SVG icons for Admin & shared chrome.
 *
 * Replaces Material Symbols text ligatures that either lack font-family rules
 * or are omitted from the subsetted icon font.
 */

type KitIconProps = {
  name: string;
  size?: number;
  className?: string;
};

export const SUPPORTED_KIT_ICONS = [
  "play_circle",
  "movie",
  "subtitles",
  "mail",
  "auto_awesome",
  "notifications",
  "more_horiz",
  "person_add",
  "bolt",
  "webhook",
  "download",
  "checklist",
  "playlist_add",
  "refresh",
  "verified_user",
] as const;

export type KitIconName = (typeof SUPPORTED_KIT_ICONS)[number];

export default function KitIcon({ name, size = 20, className }: KitIconProps) {
  const common = {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.85,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true as const,
    focusable: "false" as const,
    className: className ? `kit-icon ${className}` : "kit-icon",
    "data-icon": name,
  };

  switch (name) {
    case "play_circle":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="9.25" />
          <polygon points="10 8.5 16 12 10 15.5 10 8.5" fill="currentColor" stroke="none" />
        </svg>
      );
    case "movie":
      return (
        <svg {...common}>
          <rect x="3" y="5" width="18" height="14" rx="2" />
          <path d="M3 10h18" />
          <path d="M7.5 5l2.5 5" />
          <path d="M13.5 5l2.5 5" />
        </svg>
      );
    case "subtitles":
      return (
        <svg {...common}>
          <rect x="2.75" y="4.75" width="18.5" height="14.5" rx="2.25" />
          <path d="M7 11.5h4" />
          <path d="M13.5 11.5H17" />
          <path d="M7 15h7" />
          <path d="M16 15h1" />
        </svg>
      );
    case "mail":
      return (
        <svg {...common}>
          <rect x="3" y="5" width="18" height="14" rx="2" />
          <path d="M4 7l8 6 8-6" />
        </svg>
      );
    case "auto_awesome":
      return (
        <svg {...common}>
          <path d="M10.5 3.5L12.3 8.2L17 10L12.3 11.8L10.5 16.5L8.7 11.8L4 10L8.7 8.2L10.5 3.5Z" />
          <path d="M17.5 14L18.4 16.3L20.7 17.2L18.4 18.1L17.5 20.4L16.6 18.1L14.3 17.2L16.6 16.3L17.5 14Z" />
        </svg>
      );
    case "notifications":
      return (
        <svg {...common}>
          <path d="M18 9a6 6 0 1 0-12 0c0 5-2 6.5-2 6.5h16s-2-1.5-2-6.5" />
          <path d="M10 19a2 2 0 0 0 4 0" />
        </svg>
      );
    case "more_horiz":
      return (
        <svg {...common} fill="currentColor" stroke="none">
          <circle cx="6" cy="12" r="1.75" />
          <circle cx="12" cy="12" r="1.75" />
          <circle cx="18" cy="12" r="1.75" />
        </svg>
      );
    case "person_add":
      return (
        <svg {...common}>
          <circle cx="9.5" cy="8" r="3.5" />
          <path d="M3.5 19c0-3.2 2.7-5 6-5s6 1.8 6 5" />
          <path d="M18.5 8v6" />
          <path d="M15.5 11h6" />
        </svg>
      );
    case "bolt":
      return (
        <svg {...common}>
          <path d="M13.5 2.75L5.5 13h5.5l-1 8.25L18.5 11H13l.5-8.25Z" />
        </svg>
      );
    case "webhook":
      return (
        <svg {...common}>
          <circle cx="12" cy="6.5" r="2.25" />
          <circle cx="6.5" cy="16.5" r="2.25" />
          <circle cx="17.5" cy="16.5" r="2.25" />
          <path d="M10.8 8.5L7.6 14.3" />
          <path d="M13.2 8.5l3.2 5.8" />
          <path d="M8.8 16.5h6.4" />
        </svg>
      );
    case "download":
      return (
        <svg {...common}>
          <path d="M12 4v11" />
          <path d="M7.5 10.5L12 15l4.5-4.5" />
          <path d="M4.5 19h15" />
        </svg>
      );
    case "checklist":
      return (
        <svg {...common}>
          <path d="M4 7.5l2 2 3.5-3.5" />
          <path d="M12.5 8H20" />
          <path d="M4 16l2 2 3.5-3.5" />
          <path d="M12.5 16.5H20" />
        </svg>
      );
    case "playlist_add":
      return (
        <svg {...common}>
          <path d="M4 7h12" />
          <path d="M4 11.5h12" />
          <path d="M4 16h7" />
          <path d="M17 13v6" />
          <path d="M14 16h6" />
        </svg>
      );
    case "refresh":
      return (
        <svg {...common}>
          <path d="M20 12a8 8 0 1 1-2.34-5.66L20 8.5" />
          <path d="M20 4v4.5h-4.5" />
        </svg>
      );
    case "verified_user":
      return (
        <svg {...common}>
          <path d="M12 3l7 3v5.5c0 4.5-3 7.8-7 9.5-4-1.7-7-5-7-9.5V6l7-3Z" />
          <path d="M9 12.2l2 2 4.2-4.2" />
        </svg>
      );
    default:
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="8" />
        </svg>
      );
  }
}
