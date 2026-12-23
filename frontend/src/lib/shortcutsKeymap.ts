/**
 * Single source of truth for Projectionist keyboard shortcuts.
 *
 * Shared by:
 *  - Watch player keyboard dispatch (`watchNew.ts` / `LibraryPlayer.tsx`)
 *  - Help & shortcuts page (`/help`)
 *  - Global `?` keyboard shortcuts dialog (`KeyboardHelpModal.tsx`)
 *
 * Keep Watch entries aligned with `design/specs/watch.md` and
 * `design/boards/more/help-shortcuts.html`.
 */

/** New-look skip: ±10 s on the buttons and plain arrows. */
export const WATCH_SKIP_SECONDS = 10;
/** Shift+←/→ and double-tap at the picture's edges. */
export const WATCH_LONG_SKIP_SECONDS = 30;
export const WATCH_VOLUME_STEP = 0.1;

/**
 * Runtime key bindings read directly by `watchKeyAction()` in `watchNew.ts`.
 * Keeping these here guarantees the Watch player and the rendered tables can never drift.
 */
export const WATCH_KEY_SETS = {
  toggle: [" ", "k", "K", "s", "S"],
  skipBack: ["ArrowLeft", "j", "J", "a", "A"],
  skipForward: ["ArrowRight", "l", "L", "d", "D"],
  longSkipBack: ["ArrowLeft"],
  longSkipForward: ["ArrowRight"],
  volumeUp: ["ArrowUp"],
  volumeDown: ["ArrowDown"],
  mute: ["m", "M"],
  captions: ["c", "C"],
  fullscreen: ["f", "F"],
  escape: ["Escape"],
  speed2x: ["2"],
  speedUp: [">"],
  speedDown: ["<"],
  next: ["n", "N"],
  subtitleEarlier: ["["],
  subtitleLater: ["]"],
} as const;

export type ShortcutScope = "watching" | "global" | "live";

export type ShortcutEntry = {
  id: string;
  /** Individual keycap labels rendered inside `<kbd>` elements. */
  keycaps: readonly string[];
  /** Flat label string for compact views and compatibility exports. */
  keys: string;
  /** Normalized key identifiers bound to this entry within its scope (uniqueness-tested). */
  bindings: readonly string[];
  description: string;
};

export type ShortcutGroup = {
  id: ShortcutScope;
  title: string;
  summary: string;
  testId: string;
  entries: readonly ShortcutEntry[];
};

export const WATCHING_SHORTCUT_ENTRIES: readonly ShortcutEntry[] = [
  {
    id: "watch-toggle",
    keycaps: ["Space", "K", "S"],
    keys: "Space, K, S",
    bindings: [" ", "k", "s"],
    description: "Play or pause",
  },
  {
    id: "watch-skip-back",
    keycaps: ["←", "J", "A"],
    keys: "←, J, A",
    bindings: ["ArrowLeft", "j", "a"],
    description: `Back ${WATCH_SKIP_SECONDS} seconds`,
  },
  {
    id: "watch-skip-forward",
    keycaps: ["→", "L", "D"],
    keys: "→, L, D",
    bindings: ["ArrowRight", "l", "d"],
    description: `Forward ${WATCH_SKIP_SECONDS} seconds`,
  },
  {
    id: "watch-long-skip",
    keycaps: ["Shift + ←", "Shift + →"],
    keys: "Shift + ← / →",
    bindings: ["Shift+ArrowLeft", "Shift+ArrowRight"],
    description: `Back or forward ${WATCH_LONG_SKIP_SECONDS} seconds`,
  },
  {
    id: "watch-volume",
    keycaps: ["↑", "↓"],
    keys: "↑ / ↓",
    bindings: ["ArrowUp", "ArrowDown"],
    description: "Volume up or down",
  },
  {
    id: "watch-fullscreen",
    keycaps: ["F"],
    keys: "F",
    bindings: ["f"],
    description: "Full screen",
  },
  {
    id: "watch-mute",
    keycaps: ["M"],
    keys: "M",
    bindings: ["m"],
    description: "Mute or unmute",
  },
  {
    id: "watch-subtitles",
    keycaps: ["C"],
    keys: "C",
    bindings: ["c"],
    description: "Subtitles on or off",
  },
  {
    id: "watch-subtitle-timing",
    keycaps: ["[", "]"],
    keys: "[ / ]",
    bindings: ["[", "]"],
    description: "Subtitle timing −0.1 s / +0.1 s (while Audio & subtitles is open)",
  },
  {
    id: "watch-speed-2x",
    keycaps: ["2"],
    keys: "2",
    bindings: ["2"],
    description: "2× speed on or off",
  },
  {
    id: "watch-speed-hold",
    keycaps: ["Hold Shift"],
    keys: "Hold Shift",
    bindings: ["Hold:Shift"],
    description: "Play at 2× while held",
  },
  {
    id: "watch-speed-step",
    keycaps: ["<", ">"],
    keys: "< / >",
    bindings: ["<", ">"],
    description: "Slower or faster",
  },
  {
    id: "watch-next-episode",
    keycaps: ["N"],
    keys: "N",
    bindings: ["n"],
    description: "Next episode",
  },
  {
    id: "watch-reveal-controls",
    keycaps: ["Tab"],
    keys: "Tab",
    bindings: ["Tab"],
    description: "Reveal controls and focus Play",
  },
  {
    id: "watch-escape",
    keycaps: ["Esc"],
    keys: "Esc",
    bindings: ["Escape"],
    description: "Close a panel, then leave full screen",
  },
];

export const GLOBAL_SHORTCUT_ENTRIES: readonly ShortcutEntry[] = [
  {
    id: "global-search",
    keycaps: ["/"],
    keys: "/",
    bindings: ["/"],
    description: "Search (or focus the composer in Chat)",
  },
  {
    id: "global-search-chord",
    keycaps: ["⌘ / Ctrl + K"],
    keys: "⌘ / Ctrl + K",
    bindings: ["Mod+k"],
    description: "Jump to Search from anywhere",
  },
  {
    id: "global-help",
    keycaps: ["?"],
    keys: "?",
    bindings: ["?"],
    description: "Show this keyboard shortcuts list",
  },
  {
    id: "global-new-chat",
    keycaps: ["⌘ / Ctrl + N"],
    keys: "⌘ / Ctrl + N",
    bindings: ["Mod+n"],
    description: "Start a new curator conversation (in Chat)",
  },
  {
    id: "global-escape",
    keycaps: ["Esc"],
    keys: "Esc",
    bindings: ["Escape"],
    description: "Close an open menu, panel, or dialog",
  },
];

export const LIVE_SHORTCUT_ENTRIES: readonly ShortcutEntry[] = [
  {
    id: "live-channel-step",
    keycaps: ["↑", "↓"],
    keys: "↑ / ↓",
    bindings: ["ArrowUp", "ArrowDown"],
    description: "Move between channels (or change channel while watching)",
  },
  {
    id: "live-timeline-step",
    keycaps: ["←", "→"],
    keys: "← / →",
    bindings: ["ArrowLeft", "ArrowRight"],
    description: "Move along the guide timeline",
  },
  {
    id: "live-page-step",
    keycaps: ["Page Up", "Page Down"],
    keys: "Page Up / Page Down",
    bindings: ["PageUp", "PageDown"],
    description: "Scroll the guide by an hour (or step channels)",
  },
  {
    id: "live-home",
    keycaps: ["Home"],
    keys: "Home",
    bindings: ["Home"],
    description: "Jump back to On now",
  },
  {
    id: "live-tune",
    keycaps: ["Enter"],
    keys: "Enter",
    bindings: ["Enter"],
    description: "Tune the selected channel",
  },
  {
    id: "live-info",
    keycaps: ["I"],
    keys: "I",
    bindings: ["i"],
    description: "Show program details in the guide",
  },
  {
    id: "live-guide",
    keycaps: ["G"],
    keys: "G",
    bindings: ["g"],
    description: "Open the guide while watching live",
  },
  {
    id: "live-source-filter",
    keycaps: ["F"],
    keys: "F",
    bindings: ["f"],
    description: "Switch the guide between all, Projectionist and antenna channels",
  },
  {
    id: "live-toggle",
    keycaps: ["Space", "K"],
    keys: "Space, K",
    bindings: [" ", "k"],
    description: "Start live playback if it hasn't begun (Live can't be paused)",
  },
  {
    id: "live-mute",
    keycaps: ["M"],
    keys: "M",
    bindings: ["m"],
    description: "Mute or unmute",
  },
  {
    id: "live-subtitles",
    keycaps: ["C"],
    keys: "C",
    bindings: ["c"],
    description: "Subtitles on or off",
  },
  {
    id: "live-escape",
    keycaps: ["Esc"],
    keys: "Esc",
    bindings: ["Escape"],
    description: "Close details or return to full screen",
  },
];

export const SHORTCUT_GROUPS: readonly ShortcutGroup[] = [
  {
    id: "watching",
    title: "Watching",
    summary: "Work while a movie or episode is playing.",
    testId: "keyboard-help-player",
    entries: WATCHING_SHORTCUT_ENTRIES,
  },
  {
    id: "global",
    title: "Navigation & search",
    summary: "Available anywhere when focus is not in a text field.",
    testId: "keyboard-help-global",
    entries: GLOBAL_SHORTCUT_ENTRIES,
  },
  {
    id: "live",
    title: "Live TV & guide",
    summary: "Navigate the channel grid and live player from the keyboard.",
    testId: "keyboard-help-live",
    entries: LIVE_SHORTCUT_ENTRIES,
  },
];

/** Flat Watching shortcuts list derived from the shared keymap. */
export const WATCH_SHORTCUTS: { keys: string; description: string }[] =
  WATCHING_SHORTCUT_ENTRIES.map(({ keys, description }) => ({ keys, description }));

type EditableTargetLike = {
  tagName?: string | null;
  isContentEditable?: boolean | null;
  getAttribute?: (name: string) => string | null;
  closest?: (selector: string) => unknown;
};

const EDITABLE_SELECTOR =
  'input, textarea, select, [contenteditable="true"], [contenteditable=""], [contenteditable="plaintext-only"]';

/**
 * True when focus sits inside a form control or editable surface, so single-key
 * shortcuts like `?` or `/` must not steal typing.
 */
export function isEditableShortcutTarget(target: unknown): boolean {
  if (!target || typeof target !== "object") return false;
  const el = target as EditableTargetLike;
  const tag = String(el.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return true;
  if (el.isContentEditable) return true;
  const contentEditable = el.getAttribute?.("contenteditable");
  if (
    contentEditable === "" ||
    contentEditable === "true" ||
    contentEditable === "plaintext-only"
  ) {
    return true;
  }
  if (typeof el.closest === "function" && el.closest(EDITABLE_SELECTOR)) {
    return true;
  }
  return false;
}

export type ShortcutKeyEventLike = {
  key?: string | null;
  ctrlKey?: boolean | null;
  metaKey?: boolean | null;
  altKey?: boolean | null;
  repeat?: boolean | null;
  defaultPrevented?: boolean | null;
  target?: unknown;
};

/** True when a keydown event should open the global `?` keyboard shortcuts dialog. */
export function isShortcutsHelpKey(event: ShortcutKeyEventLike | null | undefined): boolean {
  if (!event || event.defaultPrevented || event.repeat) return false;
  if (event.metaKey || event.ctrlKey || event.altKey) return false;
  if (event.key !== "?") return false;
  return !isEditableShortcutTarget(event.target);
}
