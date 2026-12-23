/**
 * Pure helpers for browser code sign-in (/sign-in/code) and /link approval (11h).
 * DOM-free so every rule is unit-testable without a browser.
 */

export const DEVICE_CODE_LENGTH = 6;
export const DEVICE_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";

/** Keep only alphanumeric characters, uppercased, capped at 6 characters. */
export function normalizeDeviceCode(raw: string | null | undefined): string {
  return String(raw || "")
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .slice(0, DEVICE_CODE_LENGTH);
}

/** Format a 1–6 character code as XXX-XXX once past 3 characters. */
export function formatDeviceCode(raw: string | null | undefined): string {
  const clean = normalizeDeviceCode(raw);
  if (clean.length <= 3) return clean;
  return `${clean.slice(0, 3)}-${clean.slice(3)}`;
}

/** Split a code into 6 individual display characters (empty string if short). */
export function splitDeviceCodeChars(raw: string | null | undefined): string[] {
  const clean = normalizeDeviceCode(raw);
  const chars: string[] = [];
  for (let i = 0; i < DEVICE_CODE_LENGTH; i += 1) {
    chars.push(clean[i] || "");
  }
  return chars;
}

/** True when the input is a complete 6-character code from the allowed alphabet. */
export function isCompleteDeviceCode(raw: string | null | undefined): boolean {
  const clean = normalizeDeviceCode(raw);
  if (clean.length !== DEVICE_CODE_LENGTH) return false;
  for (let i = 0; i < clean.length; i += 1) {
    if (!DEVICE_CODE_ALPHABET.includes(clean[i])) return false;
  }
  return true;
}

/** Format remaining seconds as M:SS (clamped to 0:00). */
export function formatCountdown(seconds: number): string {
  const safe = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

/** Build the /login redirect path preserving /link and any ?code=... query. */
export function buildLinkLoginRedirect(search: string | null | undefined): string {
  const query = typeof search === "string" && search.startsWith("?") ? search : "";
  const target = `/link${query}`;
  return `/login?next=${encodeURIComponent(target)}`;
}

/** Build the absolute /link?code=... URL encoded inside the QR code. */
export function buildLinkQrUrl(origin: string, code: string): string {
  const formatted = formatDeviceCode(code);
  const base = String(origin || "").replace(/\/+$/, "");
  if (!base || !formatted) return "";
  return `${base}/link?code=${encodeURIComponent(formatted)}`;
}
