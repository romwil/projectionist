/**
 * The owner's code: step 2 of a sign-in, setting one up, and approving a device.
 * Field names follow `projectionist/web/owner_code.py`.
 */
import { api } from "./client";

export type OwnerCodeMode = "off" | "ask" | "require";

export type OwnerCodeStatus = {
  available: boolean;
  mode: OwnerCodeMode;
  set_up: boolean;
  recovery_codes_left: number;
  remind: boolean;
  /** Epoch seconds. Set while this owner's code is too new to turn the setting down. */
  can_lower_at?: number | null;
};

/** A Plex or SSO sign-in that is waiting for the code. */
export type OwnerCodeStep = {
  detail: string;
  code_required: true;
  /** False when the household requires a code and this owner has none yet. */
  set_up: boolean;
  name: string;
  method: string;
  expires_in_seconds: number;
};

export type DeviceRequest = {
  kind: "tv" | "browser" | "mac" | "iphone" | "ipad";
  /** Sent by the device that is asking, so it is shown as its own words. */
  label: string;
  code: string;
  asked_from: "home" | "outside" | "unknown";
  asked_at: number;
  expires_at: number;
  needs: "" | "code" | "set_up";
};

const post = (body: object = {}) => ({ method: "POST", body: JSON.stringify(body) });

/** The waiting step inside a failed sign-in, or null when it failed for another reason. */
export function ownerCodeStepFrom(error: unknown): OwnerCodeStep | null {
  const body = (error as { body?: { code_required?: boolean } } | null)?.body;
  return body?.code_required ? (body as OwnerCodeStep) : null;
}

export const getOwnerCodeStep = () => api<OwnerCodeStep>("/auth/owner-code/step");
export const finishOwnerCodeStep = (code: string) => api("/auth/owner-code/step", post({ code }));
export const leaveOwnerCodeStep = () => api("/auth/owner-code/step", { method: "DELETE" });

export const getOwnerCode = () => api<OwnerCodeStatus>("/auth/owner-code");
export const startOwnerCodeSetup = (code?: string) =>
  api<{ secret: string; otpauth_uri: string }>("/auth/owner-code/setup", post({ code }));
export const checkOwnerCodeSetup = (code: string) =>
  api<{ recovery_codes: string[] }>("/auth/owner-code/setup/check", post({ code }));
export const finishOwnerCodeSetup = () =>
  api<OwnerCodeStatus>("/auth/owner-code/setup/finish", post());
export const setOwnerCodeMode = (mode: OwnerCodeMode, code?: string) =>
  api<OwnerCodeStatus>("/auth/owner-code/mode", post({ mode, code }));

export const lookAtDeviceCode = (code: string) =>
  api<DeviceRequest>("/auth/device-code/look", post({ code }));
export const refuseDeviceCode = (code: string) => api("/auth/device-code/refuse", post({ code }));
