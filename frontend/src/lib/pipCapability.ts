/**
 * Picture-in-Picture capability resolution and synchronous toggle helper.
 *
 * Safari on iPad requires PiP calls to run synchronously inside the user tap
 * gesture (no `await` before calling the API) and may expose WebKit
 * presentation mode (`webkitSetPresentationMode`) even when the standard
 * `requestPictureInPicture` API is absent or rejects on HLS/MSE streams.
 */

export type PipMode = "standard" | "webkit" | "shrink";

export type PipVideoLike = {
  requestPictureInPicture?: () => Promise<unknown> | unknown;
  disablePictureInPicture?: boolean;
  webkitSupportsPresentationMode?: (mode: string) => boolean;
  webkitSetPresentationMode?: (mode: string) => void;
  webkitPresentationMode?: string;
};

export type PipDocumentLike = {
  pictureInPictureEnabled?: boolean;
  pictureInPictureElement?: unknown;
  exitPictureInPicture?: () => Promise<unknown> | unknown;
};

export const PIP_UNAVAILABLE_MESSAGE = "Picture in picture isn't available here";

export function supportsWebkitPip(video: PipVideoLike | null | undefined): boolean {
  if (!video || typeof video.webkitSetPresentationMode !== "function") return false;
  if (typeof video.webkitSupportsPresentationMode !== "function") return false;
  try {
    return Boolean(video.webkitSupportsPresentationMode("picture-in-picture"));
  } catch {
    return false;
  }
}

export function supportsStandardPip(
  video: PipVideoLike | null | undefined,
  doc: PipDocumentLike | null | undefined,
): boolean {
  if (!doc?.pictureInPictureEnabled) return false;
  if (!video || typeof video.requestPictureInPicture !== "function") return false;
  if (video.disablePictureInPicture) return false;
  return true;
}

/**
 * Choose which Picture-in-Picture path to take:
 * 1. `"standard"` — W3C `video.requestPictureInPicture()`
 * 2. `"webkit"` — Safari `video.webkitSetPresentationMode("picture-in-picture")`
 * 3. `"shrink"` — in-page mini-player fallback
 */
export function resolvePipCapability(
  video: PipVideoLike | null | undefined,
  doc: PipDocumentLike | null | undefined = typeof document !== "undefined" ? document : null,
): PipMode {
  if (supportsStandardPip(video, doc)) return "standard";
  if (supportsWebkitPip(video)) return "webkit";
  return "shrink";
}

/** Whether any native PiP API is available (either standard or WebKit). */
export function hasNativePipSupport(
  video: PipVideoLike | null | undefined,
  doc: PipDocumentLike | null | undefined = typeof document !== "undefined" ? document : null,
): boolean {
  if (video) return resolvePipCapability(video, doc) !== "shrink";
  return Boolean(doc?.pictureInPictureEnabled);
}

/** True only while the video is actually presented in Picture-in-Picture. */
export function isVideoInPiP(
  video: PipVideoLike | null | undefined,
  doc: PipDocumentLike | null | undefined = typeof document !== "undefined" ? document : null,
): boolean {
  if (doc?.pictureInPictureElement != null) {
    if (!video || doc.pictureInPictureElement === video) return true;
  }
  return video?.webkitPresentationMode === "picture-in-picture";
}

function tryWebkitEnter(video: PipVideoLike | null | undefined): boolean {
  if (!supportsWebkitPip(video) || !video?.webkitSetPresentationMode) return false;
  try {
    video.webkitSetPresentationMode("picture-in-picture");
    return true;
  } catch {
    return false;
  }
}

export type TogglePipOptions = {
  video: PipVideoLike | null | undefined;
  doc?: PipDocumentLike | null | undefined;
  onShrink?: () => void;
  onUnavailable?: (message: string) => void;
};

/**
 * Enter or exit Picture-in-Picture synchronously from a click/tap handler.
 *
 * Never awaits before calling the browser API so Safari keeps the user gesture.
 * If PiP cannot start, falls back to `onShrink` and calls `onUnavailable` with
 * {@link PIP_UNAVAILABLE_MESSAGE} — never a silent no-op.
 */
export function togglePictureInPicture({
  video,
  doc = typeof document !== "undefined" ? document : null,
  onShrink,
  onUnavailable,
}: TogglePipOptions): PipMode | "exit" {
  const failToShrink = () => {
    onUnavailable?.(PIP_UNAVAILABLE_MESSAGE);
    onShrink?.();
  };

  if (isVideoInPiP(video, doc)) {
    if (doc?.pictureInPictureElement != null && typeof doc.exitPictureInPicture === "function") {
      try {
        const res = doc.exitPictureInPicture();
        if (res && typeof (res as Promise<unknown>).catch === "function") {
          (res as Promise<unknown>).catch(() => {});
        }
      } catch {
        // Ignore exit failure.
      }
      return "exit";
    }
    if (video?.webkitPresentationMode === "picture-in-picture" && typeof video.webkitSetPresentationMode === "function") {
      try {
        video.webkitSetPresentationMode("inline");
      } catch {
        // Ignore exit failure.
      }
      return "exit";
    }
  }

  const mode = resolvePipCapability(video, doc);
  if (mode === "standard" && video?.requestPictureInPicture) {
    try {
      const pending = video.requestPictureInPicture();
      if (pending && typeof (pending as Promise<unknown>).catch === "function") {
        (pending as Promise<unknown>).catch(() => {
          if (!tryWebkitEnter(video)) failToShrink();
        });
      }
      return "standard";
    } catch {
      if (tryWebkitEnter(video)) return "webkit";
      failToShrink();
      return "shrink";
    }
  }

  if (mode === "webkit") {
    if (tryWebkitEnter(video)) return "webkit";
    failToShrink();
    return "shrink";
  }

  failToShrink();
  return "shrink";
}
