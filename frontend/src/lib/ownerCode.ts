import type { DeviceRequest } from "../api/ownerCode";

/** Six digits, however they were typed or pasted ("123 456"). */
export function codeDigits(value: string): string {
  return String(value || "")
    .replace(/\D/g, "")
    .slice(0, 6);
}

export function askedFrom(request: Pick<DeviceRequest, "asked_from">): string {
  if (request.asked_from === "home") return "Your home network";
  return request.asked_from === "outside" ? "Outside your home" : "We can’t tell";
}

const KIND_LABEL: Record<string, string> = {
  tv: "Apple TV",
  browser: "Browser",
  mac: "Mac app",
  iphone: "iPhone app",
  ipad: "iPad app",
};

/** `Apple TV · “Living room”`. A device that sent no name of its own is just its kind. */
export function askedWhat(request: Pick<DeviceRequest, "kind" | "label">): string {
  const kind = KIND_LABEL[request.kind] || "Device";
  const label = request.label.trim();
  return !label || label === kind ? kind : `${kind} · “${label}”`;
}

export function askedWhen(askedAt: number, nowMs = Date.now()): string {
  const minutes = Math.floor((nowMs / 1000 - askedAt) / 60);
  return minutes < 1 ? "Just now" : `${minutes} min ago`;
}

export function signedInWith(method: string): string {
  return method.startsWith("plex") ? "Plex" : "single sign-on";
}

/** The key in groups of four, to read off the screen and type. */
export function spacedKey(secret: string): string {
  return secret.replace(/(.{4})(?=.)/g, "$1 ");
}

export function recoveryFile(codes: string[], host: string): string {
  return [
    `Projectionist recovery codes for ${host}`,
    "Each one works once, in place of the code from your authenticator app.",
    "",
    ...codes,
    "",
  ].join("\n");
}
