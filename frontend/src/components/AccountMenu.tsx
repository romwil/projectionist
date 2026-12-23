import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent, type TouchEvent } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { patchAuthMe } from "../api/client";
import { useFocusTrap } from "../hooks/useFocusTrap";
import { loadAuthSessionUser, loadAuthSnapshot } from "../lib/authGate.js";
import { accountRoleLabel, avatarInitial, buildAccountMenu, nextMenuIndex } from "../lib/accountMenu";
import { resolveAvatarSrc } from "../lib/avatarSrc.js";
import { signOut } from "../lib/signOut.js";
import { ringShare } from "../lib/bellPanel";
import { useBulkProgressState } from "./BulkActionProgress";
import { applyUiTheme, loadStoredUiTheme, resolveEffectiveTheme } from "../lib/uiPrefs.js";

/** Below this width the menu is a bottom sheet (design/specs/app-shell.md). */
const PHONE_QUERY = "(max-width: 899.98px)";
/** A downward swipe this long closes the sheet. */
const SWIPE_CLOSE_PX = 60;

type ShellUser = {
  display_name?: string | null;
  avatar_url?: string | null;
  role?: string | null;
};

function useShellUser(): ShellUser | null {
  const [user, setUser] = useState<ShellUser | null>(null);
  useEffect(() => {
    let cancelled = false;
    loadAuthSnapshot()
      .then(async (snap: any) => {
        const next = snap.user || (snap.multiUserEnabled ? null : await loadAuthSessionUser());
        if (!cancelled) setUser(next || null);
      })
      .catch(() => {
        if (!cancelled) setUser(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);
  return user;
}

function useIsPhone() {
  const [phone, setPhone] = useState(() =>
    typeof window !== "undefined" && typeof window.matchMedia === "function"
      ? window.matchMedia(PHONE_QUERY).matches
      : false,
  );
  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") return undefined;
    const media = window.matchMedia(PHONE_QUERY);
    const sync = () => setPhone(media.matches);
    sync();
    media.addEventListener?.("change", sync);
    return () => media.removeEventListener?.("change", sync);
  }, []);
  return phone;
}

function ShellAvatar({ user, className = "" }: { user: ShellUser | null; className?: string }) {
  const [failed, setFailed] = useState(false);
  const src = resolveAvatarSrc(user?.avatar_url, undefined);
  return (
    <span className={`shell-avatar ${className}`.trim()} aria-hidden="true">
      {src && !failed ? (
        <img src={src} alt="" onError={() => setFailed(true)} />
      ) : (
        avatarInitial(user?.display_name)
      )}
    </span>
  );
}

type AccountMenuProps = {
  role?: string;
  isOwner?: boolean;
  isYouth?: boolean;
  multiUserEnabled?: boolean;
  authReady?: boolean;
  uiTheme?: string;
  onThemeChange?: (next: string) => void;
};

/**
 * The account menu: avatar button → Profile & settings, Admin (owner), Lights,
 * Help / Privacy / About, Sign out. An anchored popover at 900px and wider;
 * a bottom sheet with a trapped focus below that.
 */
export default function AccountMenu({
  role = "member",
  isOwner = false,
  isYouth = false,
  multiUserEnabled = false,
  authReady = true,
  uiTheme,
  onThemeChange,
}: AccountMenuProps) {
  const user = useShellUser();
  const isPhone = useIsPhone();
  const [open, setOpen] = useState(false);
  const [localTheme, setLocalTheme] = useState(() => loadStoredUiTheme());
  const rootRef = useRef<HTMLDivElement | null>(null);
  const buttonRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const touchStartY = useRef<number | null>(null);
  const menuId = useId();
  const theme = uiTheme ?? localTheme;
  const effectiveTheme = resolveEffectiveTheme(theme, undefined);

  const menu = buildAccountMenu({
    role: user?.role || role,
    isOwner,
    isYouth,
    multiUserEnabled,
    authReady,
  });

  const close = useCallback((returnFocus = true) => {
    setOpen(false);
    if (returnFocus) buttonRef.current?.focus();
  }, []);

  // The phone sheet traps focus; Escape closes it and focus returns to the avatar.
  const trapRef = useFocusTrap<HTMLDivElement>({
    open: open && isPhone,
    onClose: () => setOpen(false),
  });

  const items = useCallback(
    () =>
      Array.from(
        panelRef.current?.querySelectorAll<HTMLElement>(
          '[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]',
        ) || [],
      ),
    [],
  );

  // Focus the first row on open, so arrow keys work straight away.
  useEffect(() => {
    if (open) items()[0]?.focus();
  }, [open, isPhone, items]);

  // Desktop: a click outside closes the popover. The sheet has its backdrop.
  useEffect(() => {
    if (!open || isPhone) return undefined;
    const onPointer = (event: Event) => {
      const target = event.target;
      if (target instanceof Node && rootRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    return () => document.removeEventListener("mousedown", onPointer);
  }, [open, isPhone, items]);

  function onMenuKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const list = items();
    const current = list.indexOf(document.activeElement as HTMLElement);
    if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
      event.preventDefault();
      list[nextMenuIndex(list.length, current, event.key)]?.focus();
      return;
    }
    if (event.key === "Escape" && !isPhone) {
      event.preventDefault();
      close();
      return;
    }
    if (event.key === "Tab" && !isPhone) {
      setOpen(false);
    }
  }

  async function chooseTheme(next: "lights_down" | "lights_up") {
    setLocalTheme(next);
    onThemeChange?.(next);
    applyUiTheme(next);
    try {
      await patchAuthMe({ ui_theme: next });
    } catch {
      // Kept locally even when the profile API is unavailable.
    }
  }

  async function handleSignOut() {
    setOpen(false);
    await signOut();
  }

  function onTouchStart(event: TouchEvent<HTMLDivElement>) {
    touchStartY.current = event.touches[0]?.clientY ?? null;
  }

  function onTouchEnd(event: TouchEvent<HTMLDivElement>) {
    const start = touchStartY.current;
    touchStartY.current = null;
    const end = event.changedTouches[0]?.clientY;
    if (start != null && end != null && end - start > SWIPE_CLOSE_PX) close();
  }

  const name = user?.display_name || accountRoleLabel(user?.role || role);

  const panel = (
    <div
      ref={(node) => {
        panelRef.current = node;
        if (isPhone) trapRef.current = node;
      }}
      id={menuId}
      className={`account-menu${isPhone ? " account-menu-sheet" : ""}`}
      data-testid="account-menu"
      role="menu"
      aria-label="Account"
      tabIndex={-1}
      onKeyDown={onMenuKeyDown}
      onTouchStart={isPhone ? onTouchStart : undefined}
      onTouchEnd={isPhone ? onTouchEnd : undefined}
    >
      {isPhone ? <span className="account-menu-grabber" aria-hidden="true" /> : null}
      <div className="account-menu-who" role="presentation">
        <ShellAvatar user={user} />
        <span>
          <span className="account-menu-name">{name}</span>
          <span className="account-menu-role">{accountRoleLabel(user?.role || role)}</span>
        </span>
      </div>
      <div className="account-menu-sep" role="separator" />
      {menu.links.map((link) => (
        <Link
          key={link.id}
          to={link.to}
          role="menuitem"
          tabIndex={-1}
          className="account-menu-item"
          data-testid={link.testId}
          onClick={() => setOpen(false)}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            {link.icon}
          </span>
          {link.label}
        </Link>
      ))}
      <div className="account-menu-item account-menu-lights" role="group" aria-label="Lights" data-testid="account-menu-theme">
        <span className="material-symbols-outlined" aria-hidden="true">
          light_mode
        </span>
        <span aria-hidden="true">Lights</span>
        <span className="account-menu-seg">
          {(
            [
              ["lights_down", "Down", "Lights Down"],
              ["lights_up", "Up", "Lights Up"],
            ] as const
          ).map(([value, label, full]) => (
            <button
              key={value}
              type="button"
              role="menuitemradio"
              tabIndex={-1}
              aria-checked={effectiveTheme === value}
              aria-label={full}
              className={effectiveTheme === value ? "is-on" : ""}
              data-testid={`account-menu-theme-${label.toLowerCase()}`}
              onClick={() => chooseTheme(value)}
            >
              {label}
            </button>
          ))}
        </span>
      </div>
      <div className="account-menu-sep" role="separator" />
      {menu.footer.map((link) => (
        <Link
          key={link.id}
          to={link.to}
          role="menuitem"
          tabIndex={-1}
          className="account-menu-item account-menu-plain"
          data-testid={link.testId}
          onClick={() => setOpen(false)}
        >
          {link.label}
        </Link>
      ))}
      {menu.showSignOut ? (
        <>
          <div className="account-menu-sep" role="separator" />
          <button
            type="button"
            role="menuitem"
            tabIndex={-1}
            className="account-menu-item account-menu-plain"
            data-testid="account-menu-signout"
            onClick={handleSignOut}
          >
            Sign out
          </button>
        </>
      ) : null}
    </div>
  );

  // While something this person started runs, the avatar wears a progress ring (system.md §1).
  const bulk = useBulkProgressState();
  const ring = ringShare(
    bulk.active ? [{ state: "running", percent: bulk.active.total ? (bulk.active.current / bulk.active.total) * 100 : null }] : [],
  );

  return (
    <div className="account-menu-root" ref={rootRef}>
      <button
        ref={buttonRef}
        type="button"
        className={`shell-avatar-button${open ? " is-open" : ""}${ring != null ? " has-ring" : ""}`}
        style={ring != null ? ({ "--ring": `${Math.round(ring * 100)}%` } as React.CSSProperties) : undefined}
        data-ring={ring != null ? "true" : undefined}
        data-testid="account-menu-button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={`Account: ${name}`}
        onClick={() => setOpen((value) => !value)}
      >
        <ShellAvatar user={user} />
      </button>
      {open && !isPhone ? panel : null}
      {open && isPhone
        ? createPortal(
            <div className="account-menu-layer" data-testid="account-menu-layer">
              <button
                type="button"
                className="account-menu-backdrop"
                aria-label="Close account menu"
                data-testid="account-menu-backdrop"
                tabIndex={-1}
                onClick={() => close()}
              />
              {panel}
            </div>,
            document.body,
          )
        : null}
    </div>
  );
}
