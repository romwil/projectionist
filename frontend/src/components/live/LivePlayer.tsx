/** `any` in this file is API/DOM bags until Wave 4 client generics. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  downloadLiveChannelSubtitles,
  fetchNextPreroll,
  getLiveChannelSubtitles,
  stopEnginePlayback,
  tuneLiveChannel,
  leaveAntennaStream,
} from "../../api/client";
import {
  buildFlexLowerThird,
  buildOsdModel,
  classifyLiveStreamHealth,
  formatClock,
  formatWallTime,
  LIVE_CC_EMPTY_STREAM,
  LIVE_STALL_ESCALATE_MS,
  LIVE_STALL_NOTICE_MS,
  flexPlaybackPlan,
  stationIdentCard,
  type StationIdentCard,
  flexSlateCopy,
  liveCaptionAiringKey,
  liveCaptionsDefaultTrack,
  liveFlexHoldMs,
  livePadHandoff,
  liveHlsErrorPolicy,
  liveStartPositionSec,
  liveStreamUrl,
  mergeLiveCcTracks,
  recordLivePlaybackDiag,
  stepLiveStreamHealthUi,
  summarizeLiveVideoBuffer,
  liveShowsTapHint,
  liveUiStatusFromTheater,
  commitLiveUserPlaybackStatus,
  toggleLiveVideoPlayback,
  tryPlayLiveVideo,
} from "../../lib/liveChannels.js";
import { toggleTheaterFullscreen } from "../../lib/theaterPlayer.js";
import {
  clampSubtitleDelay,
  liveCaptionElapsedSecAfterRemount,
  liveSubtitleLookupSec,
  resolveSubtitlePresentation,
  silenceNativeTextTracks,
  SUBTITLE_NO_TEXT_TRACKS,
} from "../../lib/subtitleCues.js";
import { formatLiveStreamError, liveStreamHealthCopy } from "../../lib/liveChannelsCopy.js";
import { pickLiveSoftStallPhrase } from "../../lib/liveStreamSoftStallCopy.js";
import {
  isPauseBoundaryDismissed,
  pauseBoundaryForPlaybackStatus,
  pauseBoundaryOnPauseGesture,
  programEndSecFromOsd,
  shouldPromptPausePastBoundary,
} from "../../lib/livePauseBoundary.js";
import { livePrerollCueId, normalizePrerollPayload } from "../../lib/prerollClient.js";
import LiveProgramHoverCard from "./LiveProgramHoverCard";
import LiveTunersBusy, { type TunersBusyDetail } from "./LiveTunersBusy";
import { isAntennaChannelId } from "../../lib/liveChannels.js";
import TheaterPlayer from "../theater/TheaterPlayer";
import PrerollStage from "../theater/PrerollStage";
import SubtitleOverlay from "../theater/SubtitleOverlay";
import SubtitlePicker from "../theater/SubtitlePicker";
import useSubtitleCues from "../theater/useSubtitleCues.js";

/**
 * Fullscreen-capable HLS player with cable-box OSD + subtitle picker.
 */
/** Props for LivePlayer. `any` = live channel/program JSON until Wave 4. */
type LivePlayerProps = {
  channel?: any;
  channels?: any[];
  selectedProgram?: any;
  onChannelChange?: (...args: any[]) => void;
  compact?: boolean;
  autoFullscreen?: boolean;
  className?: string;
  /** Guide-from-Watch preview: mute without remounting the video. */
  muted?: boolean;
  /**
   * True while the shell is CSS-shrunk into the Guide preview slot.
   * Used to recover the video layer after expanding back to Watch.
   */
  previewLayout?: boolean;
  /** Opens the Guide with the video kept live in the preview (the Guide button and G). */
  onOpenGuide?: () => void;
};

export default function LivePlayer({
  channel,
  channels = [],
  selectedProgram = null,
  onChannelChange,
  compact = false,
  autoFullscreen = false,
  className = "",
  muted = false,
  previewLayout = false,
  onOpenGuide,
}: LivePlayerProps) {
  const [userMuted, setUserMuted] = useState(false);
  /** Antenna: both tuners in use — the join sheet. */
  const [tunersBusy, setTunersBusy] = useState<TunersBusyDetail | null>(null);
  /** Antenna: this viewer's hub ticket, given back on leave. */
  const antennaTicketRef = useRef<{ streamId: string; token: string } | null>(null);

  // A full page navigation, tab close or reload skips React cleanup, so the tuner would
  // stay held until the hub's idle timeout. Give it back on pagehide (keepalive fetch).
  // A back/forward-cache restore then has no ticket: reload so the channel tunes again.
  useEffect(() => {
    let leftOnHide = false;
    const onPageHide = () => {
      const ticket = antennaTicketRef.current;
      if (!ticket) return;
      antennaTicketRef.current = null;
      leftOnHide = true;
      leaveAntennaStream(ticket.streamId, ticket.token).catch(() => {});
    };
    const onPageShow = (event: PageTransitionEvent) => {
      if (event.persisted && leftOnHide) window.location.reload();
    };
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("pageshow", onPageShow);
    };
  }, []);
  const videoRef = useRef<any>(null);
  const nextHoverLeaveTimer = useRef<any>(null);
  const [nextHover, setNextHover] = useState<any>(null);
  const rootRef = useRef<any>(null);
  const hlsRef = useRef<any>(null);
  const statusRef = useRef("idle");
  const [rootEl, setRootEl] = useState<any>(null);
  const [mediaSrc, setMediaSrc] = useState("");
  const [mediaMode, setMediaMode] = useState("hls");
  const [attachKey, setAttachKey] = useState(0);
  const [shellOsd, setShellOsd] = useState(true);
  const networkRetriesRef = useRef(0);
  const recoverTimerRef = useRef<any>(null);
  const stallNudgeTimerRef = useRef<any>(null);
  const waitingSinceRef = useRef<any>(null);
  const mediaStalledRef = useRef(false);
  const hlsBufferStalledRef = useRef(false);
  const healthUiRef = useRef({ displayed: "ok", stickyUntil: null });
  const stallUiTimerRef = useRef<any>(null);
  const lastProgressAtRef = useRef<any>(null);
  const lastProgressTimeRef = useRef<any>(null);
  const lastMediaUrlRef = useRef("");
  const [osdTick, setOsdTick] = useState(Date.now());
  const [status, setStatus] = useState("idle");
  const [scheduleEpoch, setScheduleEpoch] = useState(0);
  const [streamHealth, setStreamHealth] = useState("ok");
  const [softStallPhrase, setSoftStallPhrase] = useState("");
  const [error, setError] = useState("");
  const [textTracks, setTextTracks] = useState<any[]>([]);
  const [activeTrack, setActiveTrack] = useState(-1);
  const [ccOpen, setCcOpen] = useState(false);
  const [narrow, setNarrow] = useState(false);
  const [plexCc, setPlexCc] = useState<any>(null);
  const [ccDownloadBusy, setCcDownloadBusy] = useState(false);
  const [ccDownloadNote, setCcDownloadNote] = useState("");
  const [subDelay, setSubDelay] = useState(0);
  const [preroll, setPreroll] = useState<any>(null); // null = none/ready; object = playing; undefined = resolving
  const [pauseBoundary, setPauseBoundary] = useState<any>(null);
  const [flexSlate, setFlexSlate] = useState("");
  const [tunedPad, setTunedPad] = useState({ isFlex: false, hasFiller: false, inProgramme: false });
  const [ident, setIdent] = useState<StationIdentCard | null>(null);
  const pauseProgramEndRef = useRef<any>(null);
  const finishThenLiveRef = useRef(false);
  const remountLiveRef = useRef<any>(null);
  const tuneOffsetSecRef = useRef<number | null>(null);
  const [tuneOffsetSec, setTuneOffsetSec] = useState<number>(0);
  // A pad clip plays from an engine session. Stop it when the player moves on.
  const fillerSessionRef = useRef<string>("");
  const lastFilePositionRef = useRef<number | null>(null);
  const flexPadWasOnRef = useRef(false);
  const flexExpiredRetriesRef = useRef(0);
  const lastFlexEdgeRef = useRef<string>("");

  const channelId = channel?.id || "";
  const osd = buildOsdModel(channel, osdTick, { selectedProgram });
  const padHandoff = livePadHandoff({
    isFlex: Boolean(osd?.isFlex),
    secondsRemaining: osd?.secondsRemaining,
    tunedIsFlex: tunedPad.isFlex,
    tunedHasFiller: tunedPad.hasFiller,
    prerollActive: Boolean(preroll),
    tunedInProgramme: tunedPad.inProgramme,
  });
  const liveCue = padHandoff.allowBumper ? livePrerollCueId(osd, osdTick) : "";
  const prerollCueRef = useRef("");
  const [prerollEpoch, setPrerollEpoch] = useState(channelId);
  if (prerollEpoch !== channelId) {
    setPrerollEpoch(channelId);
    setPreroll(null);
    setPauseBoundary(null);
    setFlexSlate("");
    setIdent(null);
    setTunedPad({ isFlex: false, hasFiller: false, inProgramme: false });
    prerollCueRef.current = "";
    finishThenLiveRef.current = false;
    pauseProgramEndRef.current = null;
    tuneOffsetSecRef.current = null;
    lastFilePositionRef.current = null;
    flexPadWasOnRef.current = false;
    flexExpiredRetriesRef.current = 0;
    lastFlexEdgeRef.current = "";
  }
  const nowPlexKey = osd?.plexRatingKey || channel?.now?.plex_rating_key || "";
  const ccAiringKey = liveCaptionAiringKey(channelId, nowPlexKey, channel?.now?.start);
  const ccAiringKeyRef = useRef(ccAiringKey);
  ccAiringKeyRef.current = ccAiringKey;
  const ccOffAiringRef = useRef("");
  const ccMerged = mergeLiveCcTracks(textTracks, plexCc);
  // Plex tracks (embedded or sidecar) are drawn by Projectionist itself, so they work
  // whether or not the Live encode carries captions.
  const activePlexTrack = ccMerged.plexTracks.find((track) => (track as any).index === activeTrack) || null;
  const plexSubs = useSubtitleCues(activePlexTrack?.proxyUrl || "");
  const nativeTrackIndex =
    typeof activeTrack === "number" && activeTrack >= 0 && !activePlexTrack ? activeTrack : -1;
  const subPresentation = resolveSubtitlePresentation({
    softTrackSelected: Boolean(activePlexTrack),
    softTrackReady: plexSubs.state === "ready",
    nativeTrackIndex,
  });
  const getSubtitleTimeSec = useCallback(() => {
    const video = videoRef.current;
    if (!video) return Number.NaN;
    const elapsed = tuneOffsetSecRef.current;
    // NaN elapsed = remount without a snapshot; omit rather than replay join-offset cues.
    if (elapsed != null && !Number.isFinite(elapsed)) return Number.NaN;
    const lookup = liveSubtitleLookupSec({
      currentTimeSec: video.currentTime,
      programElapsedSec: elapsed,
    });
    if (Number.isFinite(lookup)) lastFilePositionRef.current = lookup;
    return lookup;
  }, []);

  function rememberLiveCaptionFilePosition(video = videoRef.current) {
    const elapsed = tuneOffsetSecRef.current;
    if (elapsed != null && !Number.isFinite(elapsed)) return;
    const lookup = liveSubtitleLookupSec({
      currentTimeSec: video?.currentTime,
      programElapsedSec: elapsed,
    });
    if (Number.isFinite(lookup)) lastFilePositionRef.current = lookup;
  }

  function rebaseLiveCaptionsForRemount({ snapshot = false } = {}) {
    if (snapshot) rememberLiveCaptionFilePosition();
    tuneOffsetSecRef.current = liveCaptionElapsedSecAfterRemount(lastFilePositionRef.current);
  }

  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  function diagBase(extra = {}) {
    const video = videoRef.current;
    return {
      channelId,
      mediaUrl: lastMediaUrlRef.current || liveStreamUrl(channelId),
      playbackStatus: statusRef.current,
      streamHealth,
      video: summarizeLiveVideoBuffer(video),
      ...extra,
    };
  }

  function clearStallUiTimer() {
    if (stallUiTimerRef.current) {
      clearTimeout(stallUiTimerRef.current);
      stallUiTimerRef.current = null;
    }
  }

  function resetStallUiState() {
    clearStallUiTimer();
    healthUiRef.current = { displayed: "ok", stickyUntil: null };
    waitingSinceRef.current = null;
    mediaStalledRef.current = false;
    hlsBufferStalledRef.current = false;
    setStreamHealth("ok");
    setSoftStallPhrase("");
  }

  /**
   * Recompute raw stall signals → notice-delayed + sticky displayed health.
   * Returns displayed health; bumps OSD only when a chip newly appears (or escalates).
   */
  function recomputeStreamHealth(nowMs = Date.now(), { bump = false } = {}) {
    const video = videoRef.current;
    const waitingSince = waitingSinceRef.current;
    const waiting = waitingSince != null;
    const waitingMs = waiting ? Math.max(0, nowMs - waitingSince) : 0;
    let playheadFrozen = false;
    if (
      video
      && statusRef.current === "playing"
      && !video.paused
      && lastProgressAtRef.current != null
    ) {
      playheadFrozen = nowMs - lastProgressAtRef.current >= LIVE_STALL_ESCALATE_MS;
    }
    const raw = classifyLiveStreamHealth({
      playbackStatus: statusRef.current,
      waiting,
      mediaStalled: mediaStalledRef.current,
      hlsBufferStalled: hlsBufferStalledRef.current,
      playheadFrozen,
      waitingMs,
    });
    const prevDisplayed = healthUiRef.current.displayed;
    const nextUi = stepLiveStreamHealthUi((healthUiRef as any).current, { rawHealth: raw, nowMs });
    (healthUiRef as any).current = nextUi;
    const next = nextUi.displayed;
    setStreamHealth((prev) => (prev === next ? prev : next));
    if (next === "ok") {
      setSoftStallPhrase("");
    } else {
      // Lock one wry line for this soft-stall episode (no flicker on recompute).
      setSoftStallPhrase((phrase) => phrase || pickLiveSoftStallPhrase({ exclude: phrase }));
    }
    if (
      bump
      && next !== "ok"
      && (prevDisplayed === "ok" || (prevDisplayed === "buffering" && next === "stalled"))
    ) {
      bumpOsd();
    }
    // Arm timers so notice/hold edges fire without waiting for the 1s poll.
    armStallUiTimer(nowMs);
    return next;
  }

  function armStallUiTimer(nowMs = Date.now()) {
    if (stallUiTimerRef.current) return;
    const waitingSince = waitingSinceRef.current;
    const stickyUntil = healthUiRef.current.stickyUntil;
    let delay = null;
    if (waitingSince != null && healthUiRef.current.displayed === "ok") {
      delay = Math.max(0, LIVE_STALL_NOTICE_MS - (nowMs - waitingSince));
    } else if (stickyUntil != null && healthUiRef.current.displayed !== "ok") {
      delay = Math.max(0, stickyUntil - nowMs);
    }
    if (delay == null) return;
    stallUiTimerRef.current = setTimeout(() => {
      stallUiTimerRef.current = null;
      recomputeStreamHealth(Date.now(), { bump: true });
    }, delay);
  }

  function noteStallSignal() {
    if (waitingSinceRef.current == null) waitingSinceRef.current = Date.now();
    return recomputeStreamHealth(Date.now(), { bump: true });
  }

  function clearStallSignals({ logEvent }: any = {}) {
    const had =
      waitingSinceRef.current != null
      || mediaStalledRef.current
      || hlsBufferStalledRef.current
      || healthUiRef.current.displayed !== "ok"
      || streamHealth !== "ok";
    clearStallUiTimer();
    waitingSinceRef.current = null;
    mediaStalledRef.current = false;
    hlsBufferStalledRef.current = false;
    // Route recovery through hysteresis — do not hard-clear the chip/chrome.
    recomputeStreamHealth(Date.now(), { bump: false });
    if (had && logEvent) {
      recordLivePlaybackDiag(logEvent, diagBase());
    }
  }

  function bumpOsd() {
    setShellOsd(true);
  }

  useEffect(() => {
    const timer = setInterval(() => setOsdTick(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!rootEl || typeof ResizeObserver === "undefined") return undefined;
    let debounce: any = null;
    const ro = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect?.width || 0;
      if (debounce) clearTimeout(debounce);
      debounce = setTimeout(() => setNarrow(width < 480), 100);
    });
    ro.observe(rootEl);
    return () => {
      ro.disconnect();
      if (debounce) clearTimeout(debounce);
    };
  }, [rootEl]);

  // A Plex track belongs to one airing — drop it when the title behind the channel changes.
  useEffect(() => {
    setActiveTrack((current) => (typeof current === "string" ? -1 : current));
    setSubDelay(0);
  }, [channelId, nowPlexKey]);

  // Same caption path as library Play: our VTT proxy, fetch text CC when needed.
  useEffect(() => {
    if (!channelId) {
      setPlexCc(null);
      setCcDownloadNote("");
      return undefined;
    }
    let cancelled = false;
    setCcDownloadNote("");
    (async () => {
      try {
        const listed = await getLiveChannelSubtitles(channelId);
        if (cancelled) return;
        const first = mergeLiveCcTracks([], listed);
        let downloaded = null;
        if (first.needsFetch && listed?.can_download && !listed?.is_flex) {
          setCcDownloadNote("Finding subtitles…");
          try {
            const result = await downloadLiveChannelSubtitles(channelId);
            if (cancelled) return;
            downloaded = Array.isArray(result?.streams) ? result.streams : [];
            if (result?.ok && !downloaded.length) {
              const refreshed = await getLiveChannelSubtitles(channelId);
              if (cancelled) return;
              downloaded = refreshed?.plex_streams ?? [];
            }
          } catch {
            // Keep listed tracks — empty is better than wiping a usable sidecar.
          }
        }
        if (cancelled) return;
        const payload = { ...(listed || {}), downloaded_streams: downloaded };
        setPlexCc(payload);
        const resolved = mergeLiveCcTracks([], payload);
        const defaultTrack = liveCaptionsDefaultTrack(payload, {
          userTurnedOff: ccOffAiringRef.current === ccAiringKeyRef.current,
        });
        if (defaultTrack !== -1) setActiveTrack(defaultTrack);
        if (resolved.plexTracks.length) {
          setCcDownloadNote("");
        } else if (first.needsFetch) {
          setCcDownloadNote(String(listed?.empty_message || SUBTITLE_NO_TEXT_TRACKS));
        } else {
          setCcDownloadNote("");
        }
      } catch {
        if (!cancelled) {
          setPlexCc(null);
          setCcDownloadNote("");
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [channelId, nowPlexKey]);

  useEffect(() => {
    if (plexSubs.state !== "error" || !activePlexTrack) return;
    setActiveTrack(-1);
    setCcDownloadNote(SUBTITLE_NO_TEXT_TRACKS);
  }, [plexSubs.state, activePlexTrack]);

  // Requests a bumper only when a movie is starting — never as flex-pad filler.
  useEffect(() => {
    if (!channelId || !liveCue || !padHandoff.allowBumper) return undefined;
    const token = `${channelId}:${liveCue}`;
    if (prerollCueRef.current === token) return undefined;
    prerollCueRef.current = token;
    let cancelled = false;
    (async () => {
      try {
        const bumper = normalizePrerollPayload(await fetchNextPreroll("live"));
        if (!cancelled && padHandoff.allowBumper) setPreroll(bumper);
      } catch {
        if (!cancelled) setPreroll(null);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [channelId, liveCue, padHandoff.allowBumper]);

  // A one-frame bumper on top of a pad must not remount the slate or cancel
  // the hold-to-next-program timer. Drop it and attach the file that is due.
  useEffect(() => {
    if (padHandoff.allowBumper || !preroll) return undefined;
    setPreroll(null);
    return undefined;
  }, [padHandoff.allowBumper, preroll]);

  // Flex-end timer is independent of PrerollStage. Bumper mount used to live
  // in the tune effect and clear this hold, so China II never attached.
  useEffect(() => {
    if (!channelId || !osd?.isFlex) return undefined;
    const edgeKey = `${channelId}:${String(osd.nextStart ?? "")}`;
    if (edgeKey && lastFlexEdgeRef.current === edgeKey) return undefined;
    const wait = liveFlexHoldMs({
      nextStart: osd.nextStart,
      secondsRemaining: osd.secondsRemaining,
      nowMs: Date.now(),
    });
    const timer = window.setTimeout(() => {
      if (edgeKey) lastFlexEdgeRef.current = edgeKey;
      setScheduleEpoch((epoch) => epoch + 1);
    }, wait);
    return () => window.clearTimeout(timer);
    // remaining is sampled at flex start; nextStart is the stable edge
    // eslint-disable-next-line react-hooks/exhaustive-deps -- hold until next title, not every OSD tick
  }, [channelId, osd?.isFlex, osd?.nextStart]);

  useEffect(() => {
    if (osd?.isFlex) {
      flexPadWasOnRef.current = true;
      return;
    }
    if (flexPadWasOnRef.current) {
      flexPadWasOnRef.current = false;
      setScheduleEpoch((epoch) => epoch + 1);
    }
  }, [osd?.isFlex]);

  // While paused, ask when wall-clock crosses the program that was airing.
  useEffect(() => {
    if (status !== "paused") return undefined;
    if (pauseProgramEndRef.current == null) {
      pauseProgramEndRef.current = programEndSecFromOsd(osd);
    }
    const tick = () => {
      if (
        shouldPromptPausePastBoundary({
          paused: true,
          programEndsAtSec: pauseProgramEndRef.current,
          nowSec: Date.now() / 1000,
          dismissed: isPauseBoundaryDismissed(pauseBoundary),
        })
      ) {
        setPauseBoundary((prev: any) => (prev?.open ? prev : { open: true }));
      }
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [status, osdTick, pauseBoundary, osd]);

  // Rejoin/Finish sets `{ open: false }` so this pause does not immediately
  // re-prompt. Resume bypasses togglePlayback, which used to leave that
  // dismissal stuck. Drop it once playback leaves pause.
  useEffect(() => {
    if (status === "paused") return;
    setPauseBoundary((prev: any) => {
      const next = pauseBoundaryForPlaybackStatus(prev, status);
      return next === prev ? prev : next;
    });
  }, [status]);

  function syncTracks() {
    const video = videoRef.current;
    if (!video) return;
    const list = [];
    for (let i = 0; i < video.textTracks.length; i += 1) {
      const track = video.textTracks[i];
      list.push({
        index: i,
        label: track.label || track.language || `Track ${i + 1}`,
        language: track.language || "",
      });
    }
    setTextTracks(list);
  }

  function handleSubtitleTracks(hls: any) {
    const subs = hls?.subtitleTracks || [];
    if (subs.length) {
      setTextTracks(
        subs.map((track: any, index: any) => ({
          index,
          label: track.name || track.lang || `CC ${index + 1}`,
          language: track.lang || "",
          viaHls: true,
        })),
      );
    } else {
      syncTracks();
    }
  }

  function handleHlsError(data: any, { hls, remount }: any = {}) {
    const policy = liveHlsErrorPolicy(data, { networkRetries: networkRetriesRef.current });
    const detail = data?.details || "";
    const fatal = Boolean(data?.fatal);
    recordLivePlaybackDiag(fatal ? "hls-error-fatal" : "hls-error", diagBase({
      hlsType: data?.type,
      hlsDetails: detail,
      fatal,
      httpCode: data?.response?.code,
      fragUrl: data?.frag?.url || data?.url || "",
    }));
    networkRetriesRef.current = policy.networkRetries;
    if (policy.stall) {
      hlsBufferStalledRef.current = true;
      noteStallSignal();
    }
    if (policy.keepPlaying) {
      setStatus("playing");
      setError("");
    }
    if (policy.action === "stall-nudge") {
      if (!stallNudgeTimerRef.current) {
        stallNudgeTimerRef.current = setTimeout(() => {
          stallNudgeTimerRef.current = null;
          try {
            hlsRef.current?.startLoad?.();
            recordLivePlaybackDiag("stall-nudge-startLoad", diagBase());
          } catch {
            // ignore
          }
        }, LIVE_STALL_ESCALATE_MS);
      }
      return true;
    }
    if (policy.action === "startLoad") {
      hls?.startLoad?.();
      return true;
    }
    if (policy.action === "remount") {
      if (recoverTimerRef.current) clearTimeout(recoverTimerRef.current);
      recoverTimerRef.current = setTimeout(() => {
        recoverTimerRef.current = null;
        rebaseLiveCaptionsForRemount({ snapshot: true });
        remount?.();
      }, policy.remountDelayMs);
      return true;
    }
    if (policy.action === "recoverMedia") {
      rebaseLiveCaptionsForRemount({ snapshot: true });
      hls?.recoverMediaError?.();
      return true;
    }
    if (policy.action === "fatal") {
      setStatus("error");
      resetStallUiState();
      setError(formatLiveStreamError(data));
      return true;
    }
    return true;
  }

  function handleManifestParsed() {
    setError("");
    recordLivePlaybackDiag("manifest-parsed", diagBase());
    syncTracks();
  }

  function handlePlayerStatus(next: any) {
    if (next === "ready") setError("");
    if (next === "playing") {
      clearStallSignals({ logEvent: "video-playing" });
      lastProgressAtRef.current = Date.now();
      lastProgressTimeRef.current = videoRef.current?.currentTime;
    }
    if (next === "error") {
      setError((prev) => prev || "HLS playback is not supported in this browser.");
    }
    const mapped = liveUiStatusFromTheater(statusRef.current, next);
    statusRef.current = mapped;
    setStatus(mapped);
  }

  function handleWaiting() {
    if (statusRef.current === "loading" || statusRef.current === "paused") return;
    recordLivePlaybackDiag("video-waiting", diagBase());
    noteStallSignal();
  }

  function handleStalled() {
    if (statusRef.current === "loading" || statusRef.current === "paused") return;
    mediaStalledRef.current = true;
    recordLivePlaybackDiag("video-stalled", diagBase());
    noteStallSignal();
  }

  function handleTimeUpdate(video: any) {
    const t = video?.currentTime;
    if (
      lastProgressTimeRef.current == null
      || Math.abs(t - lastProgressTimeRef.current) >= 0.2
    ) {
      lastProgressTimeRef.current = t;
      lastProgressAtRef.current = Date.now();
      if (
        waitingSinceRef.current != null
        || mediaStalledRef.current
        || hlsBufferStalledRef.current
      ) {
        clearStallSignals({ logEvent: "playhead-advanced" });
      }
    }
    rememberLiveCaptionFilePosition(video);
  }

  function handleEnded() {
    if (finishThenLiveRef.current) {
      finishThenLiveRef.current = false;
      setPauseBoundary(null);
      pauseProgramEndRef.current = null;
      remountLiveRef.current?.();
    }
    setScheduleEpoch((epoch) => epoch + 1);
  }

  const handleVideoRef = useCallback((el: any) => {
    videoRef.current = el;
  }, []);
  const handleHlsRef = useCallback((hls: any) => {
    hlsRef.current = hls;
  }, []);
  const handleRootRef = useCallback((el: any) => {
    rootRef.current = el;
    setRootEl(el);
  }, []);
  const handleAttachApi = useCallback((api: any) => {
    remountLiveRef.current = api?.remount
      ? () => {
          finishThenLiveRef.current = false;
          rebaseLiveCaptionsForRemount({ snapshot: true });
          api.remount();
        }
      : null;
  }, []);

  useEffect(() => {
    if (!channelId || preroll) {
      setMediaSrc("");
      return undefined;
    }

    let url = liveStreamUrl(channelId);
    lastMediaUrlRef.current = url;
    setError("");
    setStatus("loading");
    resetStallUiState();
    networkRetriesRef.current = 0;
    lastProgressAtRef.current = null;
    lastProgressTimeRef.current = null;
    setTextTracks([]);
    setActiveTrack(-1);
    recordLivePlaybackDiag("tune-start", {
      channelId,
      mediaUrl: url,
    });

    let destroyed = false;
    let holdTimer: any = null;

    // Warm + start-over BEFORE the shell loadSource so tune cannot reset the
    // HLS session out from under the first playlist/segment fetches. Mid-play
    // recoveries remount HLS on the same URL (see liveHlsErrorPolicy).
    (async () => {
      let plan = flexPlaybackPlan(null);
      const antenna = isAntennaChannelId(channelId);
      setTunersBusy(null);
      try {
        const tuned = await tuneLiveChannel(channelId);
        if (antenna && tuned?.session_id && tuned?.token) {
          const ticket = { streamId: String(tuned.session_id), token: String(tuned.token) };
          if (destroyed) {
            leaveAntennaStream(ticket.streamId, ticket.token).catch(() => {});
            return;
          }
          antennaTicketRef.current = ticket;
        }
        if (tuned?.engine_session && tuned?.session_id) {
          if (destroyed) {
            stopEnginePlayback(String(tuned.session_id)).catch(() => {});
            return;
          }
          fillerSessionRef.current = String(tuned.session_id);
        }
        if (destroyed) return;
        const rawOffset = Number(tuned?.offset_ms);
        const parsedOffsetSec =
          Number.isFinite(rawOffset) && rawOffset >= 0 ? rawOffset / 1000 : null;
        tuneOffsetSecRef.current = parsedOffsetSec;
        setTuneOffsetSec(parsedOffsetSec ?? 0);
        plan = flexPlaybackPlan(tuned, Date.now(), {
          consecutiveExpired: flexExpiredRetriesRef.current,
        });
        if (plan.expired) {
          flexExpiredRetriesRef.current += 1;
        } else {
          flexExpiredRetriesRef.current = 0;
        }
        setTunedPad({
          isFlex: Boolean(tuned?.is_flex),
          hasFiller: Boolean(plan.play),
          inProgramme: Boolean(tuned?.ident || tuned?.break),
        });
        setIdent(tuned?.ident && typeof tuned.ident === "object" ? stationIdentCard(tuned.ident) : null);
        setFlexSlate(plan.slate ? plan.slateCopy || flexSlateCopy({ nextTitle: osd?.nextDisplay || osd?.nextTitle || tuned?.next_title }) : "");
        if (plan.url) {
          url = plan.url;
          lastMediaUrlRef.current = url;
        }
      } catch (err) {
        recordLivePlaybackDiag("tune-failed", {
          channelId,
          mediaUrl: url,
          message: String((err as any)?.message || err || "tune failed"),
        });
        if (antenna) {
          // Antenna has no library stream to fall back to: say why, or offer the join sheet.
          if (destroyed) return;
          const detail = (err as any)?.body?.detail;
          const code = String(detail?.code || "");
          setMediaSrc("");
          if (code === "tuners_busy" || code === "streams_busy") {
            setTunersBusy({
              channelId,
              onNow: Array.isArray(detail?.on_now) ? detail.on_now.map(String) : [],
              watching: detail?.watching && typeof detail.watching === "object" ? detail.watching : {},
            });
            setStatus("idle");
            return;
          }
          setStatus("error");
          setError(
            String(detail?.message || "").trim() ||
              (code === "no_signal" ? "There's no signal on this channel right now." : "Antenna TV isn't reachable right now."),
          );
          return;
        }
        // Best-effort — player still attempts the stream; errors surface via hls.js.
      }
      if (destroyed) return;
      if (plan.holdMs > 0) {
        holdTimer = window.setTimeout(() => {
          if (!destroyed) setScheduleEpoch((epoch) => epoch + 1);
        }, plan.holdMs);
      }
      // Flex with a filler URL plays in the shared shell. Returning early used
      // to leave an empty <video> covering the stage while Up next kept moving.
      if (plan.play) {
        setMediaMode(plan.progressive ? "progressive" : "hls");
        setMediaSrc(url);
        return;
      }
      setMediaSrc("");
      if (plan.holdMs > 0) {
        setStatus("playing");
        return;
      }
      setMediaMode("hls");
      setMediaSrc(url);
    })();

    return () => {
      destroyed = true;
      if (fillerSessionRef.current) {
        stopEnginePlayback(fillerSessionRef.current).catch(() => {});
        fillerSessionRef.current = "";
      }
      if (antennaTicketRef.current) {
        const ticket = antennaTicketRef.current;
        antennaTicketRef.current = null;
        leaveAntennaStream(ticket.streamId, ticket.token).catch(() => {});
      }
      if (holdTimer) window.clearTimeout(holdTimer);
      if (recoverTimerRef.current) {
        clearTimeout(recoverTimerRef.current);
        recoverTimerRef.current = null;
      }
      if (stallNudgeTimerRef.current) {
        clearTimeout(stallNudgeTimerRef.current);
        stallNudgeTimerRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- tune per channel / bumper / flex hold
  }, [channelId, preroll, scheduleEpoch]);

  useEffect(() => {
    if (!channelId) return undefined;
    const tick = setInterval(() => {
      recomputeStreamHealth(Date.now(), { bump: true });
    }, 1000);
    return () => clearInterval(tick);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- poll per channel tune
  }, [channelId]);

  useEffect(() => {
    if (!attachKey) return;
    // After remount currentTime is already 0 — rebase from the pre-reset snapshot,
    // do not look up against the new timeline (that would replay the join offset).
    rebaseLiveCaptionsForRemount({ snapshot: false });
  }, [attachKey]);

  useEffect(() => {
    const video = videoRef.current;
    const hls = hlsRef.current;
    if (!video) return;
    // Soft Plex overlay owns presentation — never leave HLS/browser cues showing too.
    if (subPresentation.disableAllNative) {
      if (hls && typeof hls.subtitleTrack === "number") hls.subtitleTrack = -1;
      silenceNativeTextTracks(video);
      return;
    }
    if (hls && typeof hls.subtitleTrack === "number") {
      hls.subtitleTrack = subPresentation.enableNativeTrack ? nativeTrackIndex : -1;
    }
    for (let i = 0; i < video.textTracks.length; i += 1) {
      const track = video.textTracks[i];
      track.mode =
        subPresentation.enableNativeTrack && i === nativeTrackIndex ? "showing" : "disabled";
    }
  }, [
    activeTrack,
    nativeTrackIndex,
    subPresentation.disableAllNative,
    subPresentation.enableNativeTrack,
  ]);

  function selectCcTrack(track: any) {
    if (!track || track.index === -1) {
      ccOffAiringRef.current = ccAiringKeyRef.current;
      setActiveTrack(-1);
      setCcDownloadNote("");
      bumpOsd();
      return;
    }
    if (track.viaPlex && !track.proxyUrl) {
      setActiveTrack(-1);
      setCcDownloadNote(track.unavailableReason || "This track can’t be drawn as text here.");
      bumpOsd();
      return;
    }
    setActiveTrack(track.index);
    setCcDownloadNote("");
    bumpOsd();
  }

  async function askPlexForSubtitles() {
    if (!channelId || ccDownloadBusy) return;
    setCcDownloadBusy(true);
    setCcDownloadNote("");
    try {
      const result = await downloadLiveChannelSubtitles(channelId);
      setCcDownloadNote(result?.message || (result?.ok ? "Asked Plex for subtitles." : "Plex couldn’t find subtitles."));
      if (result?.ok) {
        const refreshed = await getLiveChannelSubtitles(channelId);
        setPlexCc(refreshed || null);
      }
    } catch (error) {
      setCcDownloadNote((error as any)?.message || "Couldn’t ask Plex for subtitles.");
    } finally {
      setCcDownloadBusy(false);
      bumpOsd();
    }
  }

  function stepChannel(delta: any) {
    if (!onChannelChange || !channels.length) return;
    const idx = channels.findIndex((c) => c.id === channelId);
    const next = Math.max(0, Math.min(channels.length - 1, (idx < 0 ? 0 : idx) + delta));
    const target = channels[next];
    if (target?.id && target.id !== channelId) onChannelChange(target.id);
    bumpOsd();
  }

  function toggleFullscreen() {
    toggleTheaterFullscreen(rootRef.current, { video: videoRef.current });
    bumpOsd();
  }

  async function togglePlayback() {
    const video = videoRef.current;
    if (!video || status === "loading" || status === "error" || pauseBoundary?.open) return;
    bumpOsd();
    const wasPaused = video.paused;
    if (wasPaused) {
      // Resume segment fetching after a live pause.
      hlsRef.current?.startLoad?.();
      clearStallSignals();
      pauseProgramEndRef.current = null;
      setPauseBoundary(null);
    }
    const next = await toggleLiveVideoPlayback(video);
    if (next === "paused") {
      hlsRef.current?.stopLoad?.();
      clearStallSignals();
      pauseProgramEndRef.current = programEndSecFromOsd(osd);
      setPauseBoundary((prev: any) => {
        const nextBoundary = pauseBoundaryOnPauseGesture(prev);
        return nextBoundary === prev ? prev : nextBoundary;
      });
    }
    commitLiveUserPlaybackStatus(statusRef, next);
    setStatus(next);
  }

  function rejoinLiveNow() {
    // Suppress only for the rest of this pause. Cleared when playback resumes
    // and again at the start of the next pause gesture.
    setPauseBoundary({ open: false });
    pauseProgramEndRef.current = null;
    finishThenLiveRef.current = false;
    if (remountLiveRef.current) remountLiveRef.current();
    else {
      rebaseLiveCaptionsForRemount({ snapshot: true });
      setAttachKey((key) => key + 1);
    }
    const video = videoRef.current;
    if (video) {
      hlsRef.current?.startLoad?.();
      tryPlayLiveVideo(video).then((next) => {
        commitLiveUserPlaybackStatus(statusRef, next);
        setStatus(next);
      });
    }
  }

  function finishThenRejoinLive() {
    finishThenLiveRef.current = true;
    // Same dismissal window as Rejoin: stay shut inside this boundary, then
    // allow a later pause to prompt again.
    setPauseBoundary({ open: false });
    const video = videoRef.current;
    if (video) {
      hlsRef.current?.startLoad?.();
      tryPlayLiveVideo(video).then((next) => {
        commitLiveUserPlaybackStatus(statusRef, next);
        setStatus(next);
      });
    }
  }

  function onKeyDown(event: any) {
    const key = event.key;
    if (key === "ArrowUp") {
      event.preventDefault();
      stepChannel(-1);
    } else if (key === "ArrowDown") {
      event.preventDefault();
      stepChannel(1);
    } else if (key === "PageUp") {
      event.preventDefault();
      stepChannel(-1);
    } else if (key === "PageDown") {
      event.preventDefault();
      stepChannel(1);
    } else if ((key === "g" || key === "G") && onOpenGuide) {
      event.preventDefault();
      onOpenGuide();
    } else if (key === "m" || key === "M") {
      event.preventDefault();
      setUserMuted((value) => !value);
      bumpOsd();
    } else if (key === " " || key === "k" || key === "K") {
      event.preventDefault();
      togglePlayback();
    } else if (key === "c" || key === "C") {
      event.preventDefault();
      setCcOpen((open) => !open);
      bumpOsd();

    } else if (key === "Escape") {
      setCcOpen(false);
      bumpOsd();
    }
  }

  const isCompact = compact || narrow;
  const healthCopy = liveStreamHealthCopy(streamHealth, {
    phrase: softStallPhrase,
    allowPick: false,
  });
  const forceOsd = ccOpen || status === "loading" || status === "error" || streamHealth !== "ok";
  const showOsd = forceOsd || shellOsd;
  const flexL3 = buildFlexLowerThird(osd);
  const showTapHint = liveShowsTapHint(status);
  const showHealthChip =
    Boolean(healthCopy) && status !== "loading" && status !== "error" && !error;

  const nowSec = Date.now() / 1000;
  const startedAt =
    osd?.secondsElapsed != null ? formatWallTime(nowSec - Number(osd.secondsElapsed)) : "";
  const endsAt =
    osd?.secondsRemaining != null ? formatWallTime(nowSec + Number(osd.secondsRemaining)) : "";
  const nextLabel = osd?.nextDisplay || osd?.nextTitle || "";

  // design/boards/live-guide/desktop-live-watch: channel chip and LIVE pill on top; ON NOW,
  // the title, wall-clock progress, Up next and the control row along the bottom.
  const liveOsd = (
    <div className="live-osd-inner lw-osd">
      <div className="lw-osd-top">
        <span className="lw-osd-bug">
          {osd?.iconUrl ? <img className="live-osd-logo" src={osd.iconUrl} alt="" /> : null}
          <b className="live-osd-ch-num" data-testid="live-osd-number">
            {osd?.numberLabel ?? (osd?.number != null ? osd.number : "—")}
          </b>
          <span className="live-osd-station" data-testid="live-osd-station">
            {osd?.name || "Channel"}
          </span>
        </span>
        {osd?.rating ? (
          <span className="live-osd-rating" data-testid="live-osd-rating">
            {osd.rating}
          </span>
        ) : null}
        <span className="lw-osd-live live-tally is-on">
          <i aria-hidden="true" />
          {osd?.source === "ota" ? (
            <span
              className="material-symbols-outlined lw-osd-src"
              role="img"
              aria-label="Antenna channel"
              data-testid="live-row-source-icon"
            >
              settings_input_antenna
            </span>
          ) : null}
          LIVE
        </span>
      </div>

      <div className="lw-osd-bottom">
        <p className="lw-osd-kicker">ON NOW</p>
        <h2 className="live-osd-title" data-testid="live-osd-title">
          {osd?.title || (status === "loading" ? "Tuning…" : "Nothing scheduled")}
          {osd?.year ? (
            <span className="live-osd-year" data-testid="live-osd-year">
              {" "}
              ({osd.year})
            </span>
          ) : null}
        </h2>
        {osd?.poolNotice ? (
          <p className="live-osd-pool-notice" data-testid="live-osd-pool-notice">
            {osd.poolNotice}
          </p>
        ) : null}
        {osd?.episode && !isCompact ? (
          <p className="live-osd-episode" data-testid="live-osd-episode">
            {osd.episode}
          </p>
        ) : null}

        <div className="live-osd-progress-row">
          <span data-testid="live-osd-elapsed">{startedAt}</span>
          <div
            className="live-osd-progress"
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(osd?.percent || 0)}
            aria-label={osd?.secondsRemaining != null ? `${formatClock(osd.secondsRemaining)} left` : "Progress"}
            data-testid="live-osd-progress"
          >
            <span
              className="live-osd-progress-fill"
              style={{ width: `${Math.max(0, Math.min(100, osd?.percent || 0))}%` }}
            />
          </div>
          <span data-testid="live-osd-remaining">{endsAt}</span>
        </div>

        <div className="lw-osd-row">
          {nextLabel ? (
            <p
              className="live-osd-next"
              data-testid="live-osd-next"
              onMouseEnter={(event) => {
                if (isCompact) return;
                if (nextHoverLeaveTimer.current) {
                  clearTimeout(nextHoverLeaveTimer.current);
                  nextHoverLeaveTimer.current = null;
                }
                if (!osd?.nextProgram || osd.nextProgram.is_flex) {
                  setNextHover(null);
                  return;
                }
                const rect = event.currentTarget.getBoundingClientRect();
                setNextHover({
                  program: osd.nextProgram,
                  anchor: { top: rect.top, bottom: rect.bottom, left: rect.left },
                });
              }}
              onMouseLeave={() => {
                if (nextHoverLeaveTimer.current) clearTimeout(nextHoverLeaveTimer.current);
                nextHoverLeaveTimer.current = setTimeout(() => setNextHover(null), 160);
              }}
            >
              <b>UP NEXT</b>
              {nextLabel}
              {osd?.nextStart && !isCompact ? ` · ${formatWallTime(osd.nextStart)}` : ""}
            </p>
          ) : null}
          <span className="lw-osd-spacer" />
          {onOpenGuide ? (
            <button
              type="button"
              className="lw-osd-guide"
              onClick={onOpenGuide}
              data-testid="live-osd-guide"
              aria-keyshortcuts="G"
            >
              <span className="material-symbols-outlined" aria-hidden="true">grid_view</span>
              Guide
              <kbd className="lw-osd-kbd">G</kbd>
            </button>
          ) : null}
          <button
            type="button"
            className="lw-osd-icon"
            onClick={() => stepChannel(-1)}
            data-testid="live-osd-ch-up"
            aria-label="Channel up"
            title="Channel up (PgUp)"
          >
            <span className="material-symbols-outlined" aria-hidden="true">keyboard_arrow_up</span>
          </button>
          <button
            type="button"
            className="lw-osd-icon"
            onClick={() => stepChannel(1)}
            data-testid="live-osd-ch-down"
            aria-label="Channel down"
            title="Channel down (PgDn)"
          >
            <span className="material-symbols-outlined" aria-hidden="true">keyboard_arrow_down</span>
          </button>
          <button
            type="button"
            className="lw-osd-icon"
            onClick={() => {
              setUserMuted((value) => !value);
              bumpOsd();
            }}
            data-testid="live-osd-volume"
            aria-pressed={muted || userMuted}
            aria-label={muted || userMuted ? "Unmute" : "Mute"}
            title={muted || userMuted ? "Unmute (M)" : "Mute (M)"}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              {muted || userMuted ? "volume_off" : "volume_up"}
            </span>
          </button>
          <button
            type="button"
            className="lw-osd-icon"
            onClick={() => {
              setCcOpen((open) => !open);
              bumpOsd();
            }}
            data-testid="live-osd-cc"
            aria-expanded={ccOpen}
            aria-label="Subtitles"
            title="Subtitles (C)"
          >
            <span className="material-symbols-outlined" aria-hidden="true">subtitles</span>
          </button>
          <button
            type="button"
            className="lw-osd-icon"
            onClick={toggleFullscreen}
            data-testid="live-osd-fs"
            aria-label="Fullscreen"
            title="Fullscreen (F)"
          >
            <span className="material-symbols-outlined" aria-hidden="true">fullscreen</span>
          </button>
        </div>
      </div>

      {ccOpen ? (
        <SubtitlePicker
          testId="live-cc-picker"
          tracks={ccMerged.plexTracks}
          activeId={activeTrack}
          onSelect={selectCcTrack}
          state={activePlexTrack && plexSubs.state !== "error" ? plexSubs.state : "idle"}
          error=""
          note={ccDownloadNote}
          emptyMessage={ccMerged.hasAny ? "" : ccMerged.emptyMessage || LIVE_CC_EMPTY_STREAM}
          delaySec={subDelay}
          onDelayChange={(value) => setSubDelay(clampSubtitleDelay(value))}
          leading={ccMerged.streamTracks.map((track) => (
            <button
              key={`stream-${track.index}`}
              type="button"
              className={`ghost live-cc-option${activeTrack === track.index ? " is-active" : ""}`}
              onClick={() => selectCcTrack(track)}
            >
              {track.label}
            </button>
          ))}
          trailing={
            ccMerged.canDownload ? (
              <button
                type="button"
                className="ghost live-cc-option"
                data-testid="live-cc-ask-plex"
                disabled={ccDownloadBusy}
                onClick={askPlexForSubtitles}
              >
                {ccDownloadBusy ? "Finding subtitles…" : "Find subtitles"}
              </button>
            ) : null
          }
        />
      ) : null}
    </div>
  );

  return (
    <TheaterPlayer
      src={preroll ? "" : mediaSrc}
      className={`live-player--shell${isCompact ? " live-player--compact" : ""} ${className}`.trim()}
      testId="live-player"
      videoTestId="live-player-video"
      osdTestId="live-osd"
      autoFullscreen={autoFullscreen}
      muted={muted || userMuted}
      loading={!preroll && status === "loading"}
      loadingCopy="Tuning…"
      error={error}
      osd={liveOsd}
      osdVisible={forceOsd ? true : undefined}
      onOsdVisibility={setShellOsd}
      onStatus={handlePlayerStatus}
      onVideoRef={handleVideoRef}
      onHlsRef={handleHlsRef}
      onRootRef={handleRootRef}
      onAttachApi={handleAttachApi}
      onHlsError={handleHlsError}
      onManifestParsed={handleManifestParsed}
      onSubtitleTracks={handleSubtitleTracks}
      playMedia={tryPlayLiveVideo}
      mediaMode={mediaMode as any}
      attachKey={attachKey}
      startPositionSec={liveStartPositionSec(channelId, tuneOffsetSec)}
      onWaiting={handleWaiting}
      onStalled={handleStalled}
      onTimeUpdate={handleTimeUpdate}
      onEnded={handleEnded}
      onStageActivate={() => {
        togglePlayback();
      }}
      onKeyDown={onKeyDown}
      dataAttrs={{
        channel: channelId,
        status,
        "stream-health": streamHealth,
      }}
      healthNode={
        showHealthChip ? (
          <div
            className={`live-player-status live-player-status--health${
              streamHealth === "stalled" ? " live-player-status--stalled" : ""
            }`}
            data-testid="live-player-health"
            data-health={streamHealth}
          >
            <span className="live-player-spinner" aria-hidden="true" />
            <p>{healthCopy}</p>
          </div>
        ) : null
      }
      gestureNode={
        showTapHint ? (
          <div
            className="live-player-status live-player-status--gesture"
            data-testid="live-player-tap"
          >
            <p>{status === "paused" ? "Paused · tap to play" : "Tap to play"}</p>
          </div>
        ) : null
      }
    >
      {subPresentation.showOverlay ? (
        <SubtitleOverlay
          cues={plexSubs.cues as any}
          getTimeSec={getSubtitleTimeSec}
          delaySec={subDelay}
          testId="live-subtitle-overlay"
        />
      ) : null}

      {tunersBusy ? (
        <LiveTunersBusy
          detail={tunersBusy}
          channels={channels}
          onJoin={(id) => {
            setTunersBusy(null);
            onChannelChange?.(id);
          }}
          onClose={() => {
            setTunersBusy(null);
            onOpenGuide?.();
          }}
        />
      ) : null}

      {preroll && padHandoff.allowBumper ? (
        <PrerollStage
          src={preroll.url}
          onDone={() => setPreroll(null)}
          testId="live-preroll"
        />
      ) : null}

      {!preroll && padHandoff.showSlate && ident ? (
        <div className="live-flex-slate live-ident" data-testid="live-ident">
          {ident.logoUrl ? (
            <img className="live-ident-logo" src={ident.logoUrl} alt="" />
          ) : (
            <span className="live-ident-logo live-ident-logo--text" aria-hidden="true">
              {ident.initials}
            </span>
          )}
          <div>
            <h2 className="live-ident-name">{ident.name}</h2>
            <p className="live-ident-next">{ident.line}</p>
          </div>
        </div>
      ) : !preroll && padHandoff.showSlate && flexSlate ? (
        <div className="live-flex-slate" data-testid="live-flex-slate">
          <p className="live-flex-slate-kicker">{osd?.name || "Station"}</p>
          <h2 className="live-flex-slate-title">{flexSlate}</h2>
        </div>
      ) : null}

      {pauseBoundary?.open ? (
        <div className="live-pause-boundary" data-testid="live-pause-boundary" role="dialog" aria-modal="true">
          <div className="live-pause-boundary-card">
            <p className="live-pause-boundary-kicker">Program ended while you were paused</p>
            <h2 className="live-pause-boundary-title">What now?</h2>
            <p className="live-pause-boundary-copy muted">
              Finishing a paused file stretches the linear clock for this station —
              other stations stay on the guide. Rejoin live jumps to what&apos;s on now.
            </p>
            <div className="live-pause-boundary-actions">
              <button type="button" className="primary" data-testid="live-rejoin-live" onClick={rejoinLiveNow}>
                Rejoin live
              </button>
              <button type="button" className="ghost" data-testid="live-finish-then-live" onClick={finishThenRejoinLive}>
                Finish this, then rejoin live
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {/* Flex strip mounts on isFlex alone — never nested under showOsd / osdVisible. */}
      {flexL3 ? (
        <aside
          className={`live-flex-l3${showOsd ? " is-osd-up" : ""}`}
          data-testid="live-flex-lower-third"
          data-osd-up={showOsd ? "1" : "0"}
          aria-live="polite"
        >
          <div className="live-flex-l3-inner">
            <div className="live-flex-l3-copy">
              <p className="live-flex-l3-eyebrow" data-testid="live-flex-l3-eyebrow">
                {flexL3.eyebrow}
              </p>
              {flexL3.title ? (
                <p className="live-flex-l3-title" data-testid="live-flex-l3-title">
                  {flexL3.title}
                </p>
              ) : null}
            </div>
            {flexL3.time ? (
              <p className="live-flex-l3-countdown" data-testid="live-flex-l3-time">
                at {flexL3.time}
              </p>
            ) : null}
          </div>
        </aside>
      ) : null}

      <LiveProgramHoverCard
        program={nextHover?.program}
        kind="next"
        open={Boolean(nextHover)}
        anchor={nextHover?.anchor}
        onKeepAlive={() => {
          if (nextHoverLeaveTimer.current) {
            clearTimeout(nextHoverLeaveTimer.current);
            nextHoverLeaveTimer.current = null;
          }
        }}
        onClose={() => setNextHover(null)}
      />
    </TheaterPlayer>
  );
}
