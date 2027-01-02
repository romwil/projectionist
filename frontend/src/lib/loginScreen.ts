import type { JsonObject, JsParam } from "../api/types";
/** Pure helpers for the multi-user login screen layout and copy. */

export const AUTH_METHOD_ORDER = ["plex", "oidc", "local"];
export const SIGN_IN_METHOD_ORDER = ["passkey", ...AUTH_METHOD_ORDER];

/**
 * Stable display order for enabled auth methods.
 * Plex is first — the household front door — then SSO, then local password.
 *
 * @param {Iterable<string> | null | undefined} authMethods
 * @returns {string[]}
 */
export function resolveAuthMethods(authMethods: JsParam) {
  const enabled = new Set(
    Array.from(authMethods || [])
      .map((method) =>
        String(method || "")
          .trim()
          .toLowerCase(),
      )
      .filter(Boolean),
  );
  return AUTH_METHOD_ORDER.filter((method) => enabled.has(method));
}

/**
 * Ordered sign-in methods for the Sign in screen.
 * Passkey comes first when the server advertises it, followed by Plex, SSO, and local.
 */
export function resolveSignInMethods(authMethods: JsParam): string[] {
  const enabled = new Set(
    Array.from(authMethods || [])
      .map((method) =>
        String(method || "")
          .trim()
          .toLowerCase(),
      )
      .filter(Boolean),
  );
  return SIGN_IN_METHOD_ORDER.filter((method) => enabled.has(method));
}

/**
 * Passkeys need a named origin. An IP address cannot be a WebAuthn relying party,
 * so the Sign in screen hides the passkey button when the page is opened that way.
 */
export function hostAllowsPasskey(hostname: string | null | undefined): boolean {
  const host = String(hostname || "")
    .trim()
    .toLowerCase()
    .replace(/^\[|\]$/g, "");
  if (!host) return false;
  if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) return false;
  if (host.includes(":")) return false;
  return true;
}

/**
 * Methods the Sign in screen can actually offer on this host.
 * Passkey drops out on an IP address; the next advertised method becomes primary.
 */
export function visibleSignInMethods(
  authMethods: JsParam,
  hostname: string | null | undefined,
): string[] {
  const methods = resolveSignInMethods(authMethods);
  if (hostAllowsPasskey(hostname)) return methods;
  return methods.filter((method) => method !== "passkey");
}

/**
 * Subtitle under the Sign in heading (design/boards/auth/auth-sign-in).
 */
export function signInSubtitle(authMethods: JsParam, hostname?: string | null): string {
  const methods =
    hostname === undefined
      ? resolveSignInMethods(authMethods)
      : visibleSignInMethods(authMethods, hostname);
  if (methods.includes("passkey")) {
    return "Welcome back. A passkey is the quickest: your phone or computer confirms it's you.";
  }
  if (methods.includes("plex")) {
    return "Welcome back. Sign in with your Plex account to open your conversations and watchlist.";
  }
  return "Welcome back. Sign in to open your conversations and watchlist.";
}

/**
 * Whether the server advertises device-code browser sign-in (/sign-in/code).
 */
export function hasDeviceCodeSignIn(features?: JsonObject | null): boolean {
  if (!features) return false;
  if (features.capabilities?.device_code) return true;
  if (features.sign_in?.device_code_enabled) return true;
  const methods = Array.isArray(features.auth_methods) ? features.auth_methods : [];
  return methods.some(
    (m) =>
      String(m || "")
        .trim()
        .toLowerCase() === "device_code",
  );
}

/**
 * Resolve a safe post-login redirect target from React Router state (`from`)
 * or a `?next=...` query parameter (e.g. `/login?next=%2Flink%3Fcode%3DK7Q-4ZP`).
 * Rejects protocol-relative URLs, external URLs, control characters, and loops to `/login`.
 */
export function resolveSafeNextPath(
  stateFrom: unknown,
  search: string | null | undefined,
): string | null {
  const candidates: unknown[] = [stateFrom];
  if (typeof search === "string" && search) {
    try {
      const next = new URLSearchParams(search).get("next");
      if (next) candidates.push(next);
    } catch {
      // Ignore malformed query string
    }
  }
  for (const raw of candidates) {
    if (typeof raw !== "string") continue;
    const trimmed = raw.trim();
    if (!trimmed.startsWith("/") || trimmed.startsWith("//")) continue;
    if (trimmed.includes("\\") || Array.from(trimmed).some((ch) => ch.charCodeAt(0) < 32)) {
      continue;
    }
    if (trimmed === "/login" || trimmed.startsWith("/login?") || trimmed.startsWith("/login#")) {
      continue;
    }
    return trimmed;
  }
  return null;
}

/**
 * Show the username/password inputs immediately only when local password is the
 * sole enabled sign-in method; otherwise keep them behind the "Username and password"
 * button to match the sign-in board.
 */
export function shouldExpandLocalForm(authMethods: JsParam, hostname?: string | null): boolean {
  const methods =
    hostname === undefined
      ? resolveSignInMethods(authMethods)
      : visibleSignInMethods(authMethods, hostname);
  return methods.length === 1 && methods[0] === "local";
}

/**
 * Extract an invite token from a pasted join URL, query string, or raw token.
 * Always returns only the token string so callers navigate strictly to `/join?token=...`.
 */
export function parseInviteInput(raw: string): string {
  const trimmed = String(raw || "").trim();
  if (!trimmed) return "";

  if (/^https?:\/\//i.test(trimmed)) {
    try {
      const parsed = new URL(trimmed);
      return (parsed.searchParams.get("token") || "").trim();
    } catch {
      return "";
    }
  }

  if (trimmed.includes("token=")) {
    const queryStart = trimmed.indexOf("?");
    const query = queryStart >= 0 ? trimmed.slice(queryStart + 1) : trimmed;
    const params = new URLSearchParams(query);
    return (params.get("token") || "").trim();
  }

  if (/\s/.test(trimmed) || trimmed.includes("/")) {
    return "";
  }
  return trimmed;
}

/**
 * One-line statement of what this product is (PRD-004). A member landing on
 * a custom household domain has no guarantee the "Projectionist" brand name
 * ever appeared, so the door states the product plainly before asking them
 * to sign in.
 */
export const LOGIN_PRODUCT_STATEMENT =
  "Projectionist is your household's private movie and TV companion — chat for recommendations, browse the library, and watch together.";

/**
 * Member-facing lede under the Sign in heading.
 *
 * @param {Iterable<string> | null | undefined} authMethods
 * @returns {string}
 */
export function loginLede(authMethods: JsParam) {
  const methods = resolveAuthMethods(authMethods);
  const action = (() => {
    if (methods.length === 1 && methods[0] === "plex") {
      return "Sign in with your Plex account to open your conversations and watchlist.";
    }
    if (methods.includes("plex")) {
      return "Sign in to open your conversations and watchlist. Most households use Plex.";
    }
    return "Sign in to open your conversations and watchlist.";
  })();
  return `${LOGIN_PRODUCT_STATEMENT} ${action}`;
}

/**
 * UX-011: what /login does once features and the session are known.
 * A signed-in person never sees the sign-in form; they go to their page.
 *
 * - `setup`    — first-run install, send to /setup
 * - `redirect` — single-owner mode or an existing session, leave the door
 * - `form`     — signed out in household mode, show sign-in
 */
export function loginDoorDecision({
  features,
  me,
}: { features?: JsonObject | null; me?: JsonObject | null } = {}): "setup" | "redirect" | "form" {
  if (features?.setup_state === "setup") return "setup";
  if (!features?.features?.multi_user_enabled) return "redirect";
  if (me?.user) return "redirect";
  return "form";
}
