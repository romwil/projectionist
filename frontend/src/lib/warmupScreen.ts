/** When a start is still quiet, the warm-up screen takes over. */

export const WARMUP_AFTER_MS = 800;
export const LINE_HOLD_MS = 3_500;
export const ART_HOLD_MS = 8_000;
export const CHOICE_AFTER_MS = 45_000;
export const PREROLL_PRELOAD_LEAD_S = 5;

const STEP_STATUS: Record<string, string> = {
  waking_disk: "Waking the disk",
  probing: "Reading the film",
  remuxing: "Packing the picture",
  encoding_audio: "Preparing the sound for your speakers",
  preparing_captions: "Preparing the captions",
  falling_back: "Switching to the other projector",
  waiting_on_plex: "Waiting on the library",
  buffering: "Catching up",
};

export type WarmupHumor = "on" | "dry" | "off";

export type WarmupLines = {
  version?: number;
  general?: string[];
  steps?: Record<string, string[]>;
};

export function honestStatus(step: string, elapsedMs: number): string {
  const label = STEP_STATUS[step] || "Starting";
  const seconds = Math.max(0, Math.floor(Number(elapsedMs) / 1000));
  return `${label} · ${seconds} s`;
}

/** Pick uniformly among unused lines: step pool first, then general. Empty when spent. */
export function nextWarmupLine(
  lines: WarmupLines | null,
  step: string,
  used: ReadonlySet<string>,
  random: () => number = Math.random,
): string {
  const pickUnused = (pool: string[]): string => {
    const unused = pool
      .map((line) => String(line || "").trim())
      .filter((text) => text && !used.has(text));
    if (!unused.length) return "";
    const index = Math.floor(random() * unused.length);
    return unused[Math.min(Math.max(0, index), unused.length - 1)] || "";
  };
  return pickUnused(lines?.steps?.[step] || []) || pickUnused(lines?.general || []);
}

export function jokeForHumor(humor: WarmupHumor, line: string, choices: boolean): string {
  if (choices || humor === "dry" || humor === "off") return "";
  return line;
}

export function warmupShouldShow({
  elapsedMs,
  hasPicture,
  prerollPlaying,
}: {
  elapsedMs: number;
  hasPicture: boolean;
  prerollPlaying: boolean;
}): boolean {
  if (prerollPlaying || hasPicture) return false;
  return Number(elapsedMs) >= WARMUP_AFTER_MS;
}

export function choicesDue({ elapsedMs, hasPicture }: { elapsedMs: number; hasPicture: boolean }): boolean {
  return !hasPicture && Number(elapsedMs) >= CHOICE_AFTER_MS;
}

export function shouldPreloadDuringPreroll({
  currentTime,
  duration,
  filmReady,
}: {
  currentTime: number;
  duration: number;
  filmReady: boolean;
}): boolean {
  if (!filmReady) return false;
  if (!Number.isFinite(duration) || duration <= 0) return false;
  if (!Number.isFinite(currentTime)) return false;
  return duration - currentTime <= PREROLL_PRELOAD_LEAD_S;
}

export function artFace(elapsedMs: number, reducedMotion: boolean): "backdrop" | "poster" {
  if (reducedMotion) return "backdrop";
  const slice = Math.floor(Math.max(0, Number(elapsedMs)) / ART_HOLD_MS);
  return slice % 2 === 0 ? "backdrop" : "poster";
}

export function filmReadyForHandoff(session: { state?: string; plan?: string; engine?: boolean } | null): boolean {
  if (!session) return false;
  if (session.plan === "library") return true;
  if (session.engine === false) return true;
  return session.state === "ready";
}

/** The warm-up board's stage (design/boards/warmup/warmup-1920). */
export const WARMUP_STAGE = { width: 1920, height: 1080 } as const;
/** Below this width the warm-up is a phone page, not a scaled stage. */
export const WARMUP_PAGE_MAX_PX = 767;

/** Scale and offset that letterbox the 1920×1080 stage in the screen; `page` on phones. */
export function warmupStageFit(
  width: number,
  height: number,
): { page: boolean; scale: number; x: number; y: number } {
  const w = Number(width);
  const h = Number(height);
  if (!(w > 0) || !(h > 0)) return { page: false, scale: 0, x: 0, y: 0 };
  if (w <= WARMUP_PAGE_MAX_PX) return { page: true, scale: 1, x: 0, y: 0 };
  const scale = Math.min(w / WARMUP_STAGE.width, h / WARMUP_STAGE.height);
  return {
    page: false,
    scale,
    x: (w - WARMUP_STAGE.width * scale) / 2,
    y: (h - WARMUP_STAGE.height * scale) / 2,
  };
}

/** 10_200_000 ms → "2h 50m"; under an hour "48m". */
export function runtimeLabel(durationMs: unknown): string {
  const ms = Number(durationMs);
  if (!Number.isFinite(ms) || ms < 60_000) return "";
  const minutes = Math.round(ms / 60_000);
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}
