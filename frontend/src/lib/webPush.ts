/** Browser Web Push: permission only after a missed push, never on first visit. */

export const PUSH_DISMISS_KEY = "projectionist-push-not-now";

export function pushDismissed(): boolean {
  try {
    return window.localStorage.getItem(PUSH_DISMISS_KEY) === "1";
  } catch {
    return false;
  }
}

export function dismissPushPrompt(): void {
  try {
    window.localStorage.setItem(PUSH_DISMISS_KEY, "1");
  } catch {
    /* private mode */
  }
}

function urlBase64ToUint8Array(base64: string): BufferSource {
  const padded = `${base64}${"=".repeat((4 - (base64.length % 4)) % 4)}`;
  const raw = window.atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

export async function subscribeThisBrowser(publicKey: string): Promise<boolean> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !publicKey) {
    return false;
  }
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return false;
  const registration = await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: urlBase64ToUint8Array(publicKey),
  });
  const json = subscription.toJSON();
  const { postPushSubscription } = await import("../api/client");
  await postPushSubscription({
    endpoint: String(json.endpoint || ""),
    keys: {
      p256dh: String(json.keys?.p256dh || ""),
      auth: String(json.keys?.auth || ""),
    },
  });
  return true;
}
