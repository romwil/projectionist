/** Native sign-in sheet query. The page finishes with a one-time code. */

export type NativeSheetRequest = {
  kind: string;
  label: string;
  code_challenge: string;
  state: string;
};

const KINDS = new Set(["iphone", "ipad", "mac"]);

export function readNativeSheet(search: string): NativeSheetRequest | null {
  const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  if (params.get("native") !== "1") return null;
  const kind = String(params.get("kind") || "")
    .trim()
    .toLowerCase();
  const code_challenge = String(params.get("code_challenge") || "").trim();
  if (!KINDS.has(kind) || !code_challenge) return null;
  return {
    kind,
    label: String(params.get("label") || "").trim(),
    code_challenge,
    state: String(params.get("state") || "").trim(),
  };
}

export function nativeSheetTitle(kind: string): string {
  if (kind === "iphone") return "Sign in to set up this iPhone";
  if (kind === "ipad") return "Sign in to set up this iPad";
  return "Sign in to set up this Mac";
}

export function nativeSheetSearch(sheet: NativeSheetRequest): string {
  const params = new URLSearchParams();
  params.set("native", "1");
  params.set("kind", sheet.kind);
  if (sheet.label) params.set("label", sheet.label);
  params.set("code_challenge", sheet.code_challenge);
  if (sheet.state) params.set("state", sheet.state);
  return params.toString();
}

export function nativeSheetDone(kind: string): string {
  if (kind === "iphone") return "This iPhone is set up. Going back to Projectionist…";
  if (kind === "ipad") return "This iPad is set up. Going back to Projectionist…";
  return "This Mac is set up. Going back to Projectionist…";
}
