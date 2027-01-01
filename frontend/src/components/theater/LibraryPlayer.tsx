/** `any` in this file is API/DOM bags until Wave 4 client generics. */
import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  downloadLibraryItemSubtitles,
  preparePlayback,
  getLibraryItemSubtitles,
  getFeatures,
  beaconPlayEvents,
  openEnginePlayback,
  postPlayEvents,
  progressEnginePlayback,
  readEnginePlayback,
  reportEngineFirstFrame,
  pingLibraryPlayback,
  progressLibraryPlayback,
  seekLibraryPlayback,
  setEnginePlaybackAudio,
  setEnginePlaybackQuality,
  setLibraryPlaybackAudio,
  setLibraryPlaybackQuality,
  setLibraryPlaybackSubtitles,
  requestPreparedCopy,
  setLibraryItemWatched,
  startLibraryPlayback,
  stopEnginePlayback,
  stopLibraryPlayback,
  nativePlaybackTransport,
  failNativePlayback,
  getAuthMe,
  getMyTitlePrefs,
  putMyTitlePrefs,
  patchAuthMe,
} from "../../api/client";
import { nativeSessionForPlayer, openSession } from "../../lib/playbackSession";
import { createNoPictureRecovery, describeMediaElement, noPictureMessage } from "../../lib/noPictureRecovery";
import { offersCopy } from "../../lib/prepareForScreen";
import {
  chooseWebPlayback,
  detectBrowserPlaybackProfile,
  enginePlaybackClock,
  engineSessionForPlayer,
  evaluateEngineResumeHold,
  settleEngineFirstFrame,
} from "../../lib/enginePlayback";
import {
  createLatencyTracker,
  markFallback,
  createPlayEventLog,
  createPlayedMeter,
  isAdvancing,
  createFirstFrameGate,
  isWrongStart,
  type PlayEventKind,
  type PlayEventLog,
} from "../../lib/playEvents";
import {
  createAutoStallTracker,
  formatQualityStepDownToast,
  nextLowerQualityStep,
  autoStepAllowed,
  isCellularPhoneConnection,
  normalizeQualityMetadata,
} from "../../lib/qualityMenu";
import { toast } from "../../lib/toast";
import { isCompactPlayViewport, isPhonePlayViewport } from "../../lib/chatLayout.js";
import { useTitleDetail } from "../../hooks/useTitleDetail";
import EndCardRatingPrompt from "./EndCardRatingPrompt";
import { rememberContinueWatchingProgress } from "../../lib/exploreHubCache.js";
import { playerBarActions, shrinkOntoPage } from "../../lib/inAppPip.js";
import { hasNativePipSupport, isVideoInPiP, togglePictureInPicture } from "../../lib/pipCapability";
import {
  SEEK_FAILED_MESSAGE,
  SEEK_PICTURE_TIMEOUT_MS,
  SEEK_RESTART_DEBOUNCE_MS,
  bufferedRanges,
  capturePlaybackHoldFrame,
  createScrubCommit,
  canLocalSeekTo,
  engineSeekNeedsRestart,
  canResumeAttachedStream,
  clampTime,
  formatClockMs,
  isDocumentFullscreen,
  libraryWatchPopoutPath,
  nextEpisodeEndCardAction,
  playbackSrcForSeek,
  newStreamOffsetMs,
  playerStartPositionSec,
  playheadMsFromMedia,
  stableDurationMs,
  runEndCardBackToExplore,
  runNextEpisodeEndCard,
  msFromScrubPct,
  notePlayingBeforeHide,
  scrubPctFromMs,
  seekTimelineOriginMs,
  shouldAutoResumePlayback,
  shouldPauseOnVisibilityHide,
  shouldResumeOnPageShow,
  shouldResumeFromOffset,
  watchRec,
  watchStartIntent,
  shouldStopSessionOnPageHide,
  shouldSendProgress,
  skipDeltaForZone,
  centerPlayHoldAfterOsdHide,
  dispatchLibraryPlayKey,
  isPlayShortcutBlockedTarget,
  toggleTheaterFullscreen,
} from "../../lib/theaterPlayer.js";
import { clearPlaybackMediaSession, syncPlaybackMediaSession } from "../../lib/mediaSession.js";
import {
  UI_PREFS_CHANGED_EVENT,
  loadPauseWhenBackgrounded,
  loadPlayBlackFrame,
  persistPlayBlackFrame,
} from "../../lib/uiPrefs.js";
import {
  SUBTITLE_DELAY_STEP_SEC,
  SUBTITLE_EMPTY_TRACKS,
  SUBTITLE_NO_TEXT_TRACKS,
  clampSubtitleDelay,
  playCaptionsDefaultIndex,
  resolvePlaySubtitleTracks,
  resolveSubtitlePresentation,
  silenceNativeTextTracks,
  stepSubtitleDelay,
} from "../../lib/subtitleCues.js";
import {
  matchHlsAudioTrackIndex,
  normalizeAudioTracks,
} from "../../lib/audioTracks";
import type { AudioTrack } from "../../lib/audioTracks";
import {
  chosenSubtitleTracks,
  SUBTITLE_CHOICE_FAILED,
  SUBTITLE_SEARCH_FAILED,
  SUBTITLE_SEARCH_IDLE,
} from "../../lib/subtitleSearch";
import type { SubtitleSearchState } from "../../lib/subtitleSearch";
import SubtitleOverlay from "./SubtitleOverlay";
import useSubtitleCues from "./useSubtitleCues.js";
import { normalizePrerollPayload, shouldPlayMoviePreroll } from "../../lib/prerollClient.js";
import { entryPointName, fetchPrerollAsk, prerollSkipReason } from "../../lib/prerollAsk";
import TheaterPlayer from "./TheaterPlayer";
import LibraryPlayerOsd, { type WatchOsdPanel } from "./LibraryPlayerOsd";
import "../../styles-watch.css";
import MediaInfoPanel from "./MediaInfoPanel";
import TitleInfoPanel from "./TitleInfoPanel";
import { useAuthGate } from "../UserMenu";
import { useTrickplay } from "./useTrickplay";
import ReportMediaIssueModal from "../ReportMediaIssueModal";
import { normalizePlaybackPrefs } from "../../api/playbackPrefs";
import { chooseLibraryItemSubtitle, searchLibraryItemSubtitles } from "../../api/subtitleSearch";
import type { PlaybackPrefs, SubtitleSearchResult } from "../../api/types";
import { loadAuthSnapshot, peekAuthSnapshot } from "../../lib/authGate.js";
import { isEditableShortcutTarget } from "../../lib/shortcutsKeymap";
import { ROUTES } from "../../lib/backNav.js";
import { libraryEpisodePath, titleDetailPath } from "../../lib/titleLinks";
import {
  buildWatchCuratorContext,
  isWatchCuratorSheetViewport,
  watchCuratorPlaybackDecision,
} from "../../lib/watchCurator";
import {
  WATCH_SKIP_SECONDS,
  clampVolume,
  createShiftHold,
  formatWatchDuration,
  isStillWatchingContinueKey,
  loadAutoplayStreak,
  loadSubtitleStyle,
  movieEndCardDestinations,
  normalizeSubtitleStyle,
  persistAutoplayStreak,
  playbackPatchFromSubtitleStyle,
  subtitleStyleFromPlayback,
  resolveAutoplayCountdownSeconds,
  shouldPromptStillWatching,
  shouldShowNewMovieEndCard,
  skipIntroVisible,
  speedLabel,
  stepPlaybackSpeed,
  toggleDoubleSpeed,
  upNextCreditsMs,
  upNextEpisodeCode,
  upNextState,
  watchKeyAction,
  watchTitleBlock,
} from "../../lib/watchNew";
import type { SubtitleStyle } from "../../lib/watchNew";
import PrerollStage from "./PrerollStage";
import WarmupScreen from "./WarmupScreen";
import {
  filmReadyForHandoff,
  runtimeLabel,
  warmupShouldShow,
} from "../../lib/warmupScreen.js";

/** Signed-in profile, for per-profile subtitle Size and Position. */
/** A seek, quality or failover answer, shaped the way the player's session was at open. */
function reshapeSession(raw: any): any {
  return raw?.native ? nativeSessionForPlayer(raw) : engineSessionForPlayer(raw);
}

/**
 * While a film starts, the server may move to another way of playing it. That stream has its
 * own beginning, and nothing is attached yet, so the session simply takes it over.
 */
function streamBegins(prev: any, fresh: any): any {
  const starting = prev?.state === "starting" || prev?.state === "preparing";
  if (!prev?.native || !starting || fresh?.version == null || Number(fresh.version) === Number(prev.version)) return {};
  return { version: fresh.version, start_offset_ms: Number(fresh.start_offset_ms) || 0, backend: fresh.backend, plan: reshapeSession(fresh)?.plan ?? prev.plan };
}

function watchProfileId() {
  const snap: any = peekAuthSnapshot();
  return snap?.user?.id ?? "";
}

/** Latest buffered timestamp on a media element, used for native HLS flow tracking. */
function readVideoBufferedEnd(video: HTMLVideoElement | null | undefined): number {
  try {
    if (video?.buffered && video.buffered.length > 0) {
      const end = Number(video.buffered.end(video.buffered.length - 1));
      return Number.isFinite(end) && end > 0 ? end : 0;
    }
  } catch {
    // Ignore transient TimeRanges errors while the media element detaches.
  }
  return 0;
}

function playbackPrefsFromSnap(snap: any): PlaybackPrefs {
  const user = snap?.user;
  const isYouth = Boolean(snap?.isYouth ?? user?.is_youth);
  return normalizePlaybackPrefs(user?.playback, isYouth);
}

function watchShowKey(session: any): string {
  return (
    String(session?.show_rating_key || session?.show_title || "")
      .trim()
      .toLowerCase() || "episode"
  );
}

function displayHeadline(session: any) {
  if (!session) return "Play";
  if (session.show_title) return session.show_title;
  return session.title || "Play";
}

function displayMeta(session: any) {
  if (!session) return "";
  if (session.show_title && session.season != null && session.episode != null) {
    return `S${session.season}E${session.episode} · ${session.title || ""}`.replace(/\s·\s$/, "");
  }
  return "";
}

function displayTitle(session: any) {
  const meta = displayMeta(session);
  if (meta) return `${displayHeadline(session)} · ${meta}`;
  return displayHeadline(session);
}

/** Push a play this screen just recorded onto the Explore Continue Watching rail. */
function rememberPlayedProgress(session: any, timeMs: any, durationMs: any) {
  const ratingKey = String(session?.rating_key || "");
  if (!ratingKey) return;
  const offset = Math.max(0, Math.floor(Number(timeMs) || 0));
  const duration = Math.max(0, Math.floor(Number(durationMs) || 0));
  const finished = duration >= 30_000 && offset >= duration * 0.9;
  rememberContinueWatchingProgress({
    ratingKey,
    showRatingKey: session.show_rating_key || "",
    viewOffsetMs: finished ? 0 : offset,
    durationMs: duration,
    finished: finished || offset <= 0,
    title: session.show_title || session.title || "",
    episodeTitle: session.media_type === "episode" ? session.title || "" : "",
    mediaType: session.media_type || "",
    season: session.season,
    episode: session.episode,
    posterUrl: session.poster_url || "",
    year: session.year,
  });
}

/** Props for LibraryPlayer. `any` handlers match TheaterPlayer attach bags until Wave 4. */
type LibraryPlayerProps = {
  ratingKey?: string | number | null;
  popout?: boolean;
  floated?: boolean;
  className?: string;
  onShrink?: (...args: any[]) => void;
  onAfterPopout?: (...args: any[]) => void;
  continueAtMs?: number | null;
  onPlayhead?: (...args: any[]) => void;
};

/** How often a film that is still being made is asked whether it is ready. */
const STARTING_POLL_MS = 200;
/** The film waits this long to hear which pre-roll to play, then starts without one. */
const PREROLL_ASK_TIMEOUT_MS = 3_000;

export default function LibraryPlayer({
  ratingKey,
  popout = false,
  floated = false,
  className = "",
  onShrink,
  onAfterPopout,
  /** Set only when a reload restored a shrunk session. Null during a live shrink. */
  continueAtMs = null,
  onPlayhead,
}: LibraryPlayerProps) {
  const navigate = useNavigate();
  const location = useLocation();
  const autoplayNextRef = useRef(false);
  autoplayNextRef.current = Boolean(location.state?.autoplayNext);
  const locationRef = useRef(location);
  locationRef.current = location;
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;
  // The saved place, asked about before anything is opened.
  const [resumePlace, setResumePlace] = useState<any>(null);
  const recRef = useRef("");
  recRef.current = watchRec(location);
  const videoRef = useRef<any>(null);
  const hlsRef = useRef<any>(null);
  const sessionRef = useRef<any>(null);
  const lastProgressAtRef = useRef<any>(null);
  const startingRef = useRef(false);
  const wasPlayingBeforeHideRef = useRef(false);
  const pauseWhenBackgroundedRef = useRef(loadPauseWhenBackgrounded());
  /** True while the user is dragging the scrubber — blocks timeupdate from stealing the thumb. */
  const scrubbingRef = useRef(false);
  /** Collapses a slider burst into one seek. iPad Safari must not restart HLS per input. */
  const scrubCommitRef = useRef<any>(null);
  const commitScrubRef = useRef<any>(() => {});
  /** Collapses rapid scrub-end session restarts into one seek. */
  const seekRestartTimerRef = useRef<any>(null);
  const seekRestartPendingMsRef = useRef<any>(null);
  const seekPaintTimerRef = useRef<any>(null);
  const pictureHoldRef = useRef(false);
  const resumeHoldRef = useRef<{ sessionId: string; targetMs: number } | null>(null);
  const cancelResumeHoldRef = useRef<(() => void) | null>(null);
  const resumeOpenRef = useRef(false);
  const engineFallbackRef = useRef(false);
  const plexRecoverRef = useRef(0);
  const engineCreatedAtRef = useRef(0);
  const engineReadyAtRef = useRef(0);
  const engineClockSessionRef = useRef("");
  const engineProgressRef = useRef({ bytes: 0, buffered: 0, playhead: -1, changedAt: 0 });
  const seekReloadArmedRef = useRef(false);
  const seekRestoreMsRef = useRef<any>(null);
  const seekRestoreAttemptedRef = useRef(false);
  const seekFailedRef = useRef(false);
  const seekFailingRef = useRef(false);
  const seekCommittedMsRef = useRef<any>(null);
  const seekTimelineOriginRef = useRef(0);
  const savedMutedRef = useRef(false);
  const wasPlayingRef = useRef(true);
  // True once this play has run (or the viewer paused it). Before that, a paused element means "not started".
  const startedPlayingRef = useRef(false);
  const failSeekRef = useRef<any>(async () => {});
  const floatedRef = useRef(floated);
  const onPlayheadRef = useRef(onPlayhead);
  const continueAtMsRef = useRef(continueAtMs);
  const pendingUnmuteRef = useRef(false);
  useEffect(() => {
    floatedRef.current = floated;
    onPlayheadRef.current = onPlayhead;
    continueAtMsRef.current = continueAtMs;
    resumeOpenRef.current = resumeOpen;
  });
  /** Latest skip/toggle so the window key listener does not close over a stale render. */
  const playKeyRef = useRef<any>({ skipBy: () => {}, togglePlayback: () => {} });
  const [session, setSession] = useState<any>(null);
  const [videoEl, setVideoEl] = useState<HTMLVideoElement | null>(null);
  // Player log (play_events). Best effort: it never changes what the player does.
  const playLogRef = useRef<PlayEventLog | null>(null);
  const pendingPrerollRef = useRef<Array<{ kind: PlayEventKind; detail: Record<string, string | number | boolean> }>>([]);
  const latencyTrackerRef = useRef<ReturnType<typeof createLatencyTracker> | null>(null);
  if (!latencyTrackerRef.current) {
    latencyTrackerRef.current = createLatencyTracker({
      mark: (kind, valueMs) => {
        try {
          playLogRef.current?.mark(kind, valueMs);
        } catch {
          // dropped
        }
      },
    });
  }
  const playMeterRef = useRef<ReturnType<typeof createPlayedMeter> | null>(null);
  const playFrameGateRef = useRef(createFirstFrameGate(Date.now, SEEK_PICTURE_TIMEOUT_MS));
  const [status, setStatus] = useState("idle");
  const [error, setError] = useState("");
  const [autoQuality, setAutoQuality] = useState<boolean>(() =>
    isCellularPhoneConnection({ phone: isPhonePlayViewport() }),
  );
  const [qualitySwitching, setQualitySwitching] = useState(false);
  const [qualityError, setQualityError] = useState("");
  const autoQualityRef = useRef(autoQuality);
  autoQualityRef.current = autoQuality;
  const accountAutoQualityRef = useRef<boolean | null>(null);
  const qualitySwitchingRef = useRef(false);
  // When Auto last stepped down (ms); 0 = not yet this session. Auto may keep
  // stepping down rung by rung, at most once per AUTO_STEP_COOLDOWN_MS.
  const autoSteppedDownRef = useRef(0);
  const stallTrackerRef = useRef(createAutoStallTracker());
  const recordAutoStallRef = useRef<() => void>(() => {});
  const [resumeOpen, setResumeOpen] = useState(false);
  const [ended, setEnded] = useState(false);
  // Where the title ended, while its end card is up. Nothing after that moves the saved place.
  const finishedAtRef = useRef<number | null>(null);
  useEffect(() => {
    if (!ended) finishedAtRef.current = null;
  }, [ended]);
  const [endNote, setEndNote] = useState("");
  // UX-012/PRD-007: ask for a rating on the movie end card (never on pause).
  const isEndedMovie = ended && session?.media_type === "movie";
  const { detail: endedMovieDetail } = useTitleDetail({
    mediaType: "movie",
    itemId: session?.rating_key,
    idType: "rating_key",
    enabled: isEndedMovie,
  });
  const [playerKey, setPlayerKey] = useState(() => String(ratingKey || "").trim());
  const [skipChip, setSkipChip] = useState("");
  const [ccOpen, setCcOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [topMoreOpen, setTopMoreOpen] = useState(false);
  const [mediaInfoOpen, setMediaInfoOpen] = useState(false);
  const [titleInfoOpen, setTitleInfoOpen] = useState(false);
  const { isOwner } = useAuthGate({ redirect: false });
  const [curatorOpen, setCuratorOpen] = useState(false);
  const [curatorSheet, setCuratorSheet] = useState(() => isWatchCuratorSheetViewport());
  const curatorAutoPausedRef = useRef(false);
  // The panel covered a film that was still starting (on a phone): it starts when the panel closes.
  const [curatorHoldsStart, setCuratorHoldsStart] = useState(false);
  const [llmConfigured, setLlmConfigured] = useState(true);
  const [volume, setVolume] = useState(1);
  const [muted, setMuted] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [shiftHeld, setShiftHeld] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [subStyle, setSubStyle] = useState<SubtitleStyle>(() => loadSubtitleStyle(watchProfileId()));
  useEffect(() => {
    getAuthMe()
      .then((payload) => {
        const playback = (payload as { user?: { playback?: unknown } } | null)?.user?.playback;
        if (playback) setSubStyle(subtitleStyleFromPlayback(playback));
        // Every account reports a quality; only one the member chose may turn Auto on or off.
        const quality = playback as { default_quality?: string; default_quality_set?: boolean } | undefined;
        if (quality?.default_quality_set) {
          accountAutoQualityRef.current = quality.default_quality === "auto";
          setAutoQuality(quality.default_quality === "auto");
        }
      })
      .catch(() => {});
  }, []);
  const [subSearch, setSubSearch] = useState<SubtitleSearchState>(SUBTITLE_SEARCH_IDLE);
  /** A found file was chosen for this title, so the first track list no longer applies. */
  const subChosenRef = useRef(false);
  const [markedWatched, setMarkedWatched] = useState(false);
  const [reportOpen, setReportOpen] = useState(false);
  const [upNextDismissed, setUpNextDismissed] = useState(false);
  const [upNextStillFailed, setUpNextStillFailed] = useState(false);
  const [upNextSince, setUpNextSince] = useState(0);
  const [upNextTick, setUpNextTick] = useState(0);
  const [stillWatchingOpen, setStillWatchingOpen] = useState(false);
  const stillWatchingOpenRef = useRef(stillWatchingOpen);
  stillWatchingOpenRef.current = stillWatchingOpen;
  const stillWatchingTriggeredRef = useRef(false);
  const [autoplayStreak, setAutoplayStreak] = useState<number>(() =>
    location.state?.autoplayed
      ? Math.max(0, Math.floor(Number(location.state?.autoplayStreak) || 0))
      : 0,
  );
  const autoplayStreakRef = useRef(autoplayStreak);
  autoplayStreakRef.current = autoplayStreak;
  const userInteractedRef = useRef(false);
  const [playbackPrefs, setPlaybackPrefs] = useState<PlaybackPrefs>(() =>
    playbackPrefsFromSnap(peekAuthSnapshot()),
  );
  const [playbackPrefsLoaded, setPlaybackPrefsLoaded] = useState<boolean>(() =>
    Boolean(peekAuthSnapshot()),
  );
  const [skipFlash, setSkipFlash] = useState("");
  const upNextFiredRef = useRef(false);
  const lastSubRef = useRef<any>(null);
  const [blackFrame, setBlackFrame] = useState(() => loadPlayBlackFrame());
  const [nowMs, setNowMs] = useState(0);
  const [durationMs, setDurationMs] = useState(0);
  /** Non-null while dragging/keyboard-scrubbing — drives the range value instead of playhead. */
  const [scrubPct, setScrubPct] = useState<any>(null);
  const [bufferedEndS, setBufferedEndS] = useState(0);
  const [phone, setPhone] = useState(() => isPhonePlayViewport());
  const [compact, setCompact] = useState(() => isCompactPlayViewport());
  const [pipSupported, setPipSupported] = useState(false);
  const [pipActive, setPipActive] = useState(false);
  const [startBusy, setStartBusy] = useState(false);
  /** True while scrub/skip is waiting on a Plex session restart. */
  const [seeking, setSeeking] = useState(false);
  /** Bumps when a seek must reload the same playlist URL. */
  const [seekEpoch, setSeekEpoch] = useState(0);
  /** Hide the video element until the restarted playlist can paint. */
  const [pictureHold, setPictureHold] = useState(false);
  const [holdFrame, setHoldFrame] = useState("");
  /** Client-local movie bumper before the feature. */
  const [centerPlayOn, setCenterPlayOn] = useState(true);
  const [osdOpen, setOsdOpen] = useState(true);
  const [preroll, setPreroll] = useState<any>(null);
  // True from the film's session until we know which pre-roll plays, if any. The film waits for the answer.
  const [prerollAsking, setPrerollAsking] = useState(false);
  const prerollAskRef = useRef(0);
  const prerollPlaceRef = useRef(0);
  const behindPreroll = Boolean(preroll) || prerollAsking;
  // Loaded, not started: something covers the film. TheaterPlayer starts it when this ends.
  const filmHeld = behindPreroll || curatorHoldsStart;
  // Something else is on screen: no warm-up screen, and no hunting for a picture, until it ends.
  const filmCovered = Boolean(preroll) || curatorHoldsStart;
  const filmHeldRef = useRef(false);
  filmHeldRef.current = filmHeld;
  const [pictureOn, setPictureOn] = useState(false);
  const [waitSince, setWaitSince] = useState(0);
  const waitSinceRef = useRef(0);
  waitSinceRef.current = waitSince;
  const [waitTick, setWaitTick] = useState(0);
  const [choicesHeld, setChoicesHeld] = useState(false);
  // What to do about a video that never started; shown with the warm-up choices.
  const [startTrouble, setStartTrouble] = useState("");
  /** "Try again" after a start that died goes back to where that start was going. */
  const retryFromStartRef = useRef(false);
  const noPictureRecoveryRef = useRef(createNoPictureRecovery());
  const recoverNoPictureRef = useRef<() => void>(() => {});
  const noPictureStepAtRef = useRef(0);
  const centerTimerRef = useRef<any>(null);
  const osdOpenRef = useRef(true);

  const key = String(ratingKey || "").trim();
  if (key !== playerKey) {
    // Same player instance, new episode. Clear the end card before paint so the
    // next watch route can attach a stream instead of sitting on a dead card.
    setPlayerKey(key);
    setSpeed(1);
    setShiftHeld(false);
    setTopMoreOpen(false);
    setTitleInfoOpen(false);
    setMarkedWatched(false);
    setUpNextDismissed(false);
    setUpNextStillFailed(false);
    setUpNextSince(0);
    upNextFiredRef.current = false;
    setStillWatchingOpen(false);
    stillWatchingTriggeredRef.current = false;
    userInteractedRef.current = false;
    const incomingStreak = location.state?.autoplayed
      ? Math.max(0, Math.floor(Number(location.state?.autoplayStreak) || 0))
      : 0;
    autoplayStreakRef.current = incomingStreak;
    setAutoplayStreak(incomingStreak);
    setNowMs(0);
    setDurationMs(0);
    setEnded(false);
    setEndNote("");
    setError("");
    setResumeOpen(false);
    setResumePlace(null);
    setPreroll(null);
    prerollAskRef.current += 1;
    setPrerollAsking(false);
    setCuratorHoldsStart(false);
    setPictureOn(false);
    startedPlayingRef.current = false;
    setWaitSince(0);
    setChoicesHeld(false);
    setStartTrouble("");
    retryFromStartRef.current = false;
    noPictureRecoveryRef.current.reset();
    setSession(null);
    setSeekEpoch(0);
    setPictureHold(false);
    setHoldFrame("");
    pictureHoldRef.current = false;
    engineFallbackRef.current = false;
    engineCreatedAtRef.current = 0;
    engineReadyAtRef.current = 0;
    engineClockSessionRef.current = "";
    engineProgressRef.current = { bytes: 0, buffered: 0, playhead: -1, changedAt: 0 };
    seekTimelineOriginRef.current = 0;
    setAutoQuality(
      accountAutoQualityRef.current ?? isCellularPhoneConnection({ phone: isPhonePlayViewport() }),
    );
    setQualitySwitching(false);
    setQualityError("");
    qualitySwitchingRef.current = false;
    autoSteppedDownRef.current = 0;
    stallTrackerRef.current.reset();
  }

  // One subtitle model: real Plex tracks (embedded + sidecar) for the item being played,
  // fetched through the authenticated proxy and drawn by Projectionist.
  const subtitleKey = String(session?.rating_key || "").trim();
  const [profileId, setProfileId] = useState<string>(() => String(watchProfileId() || "").trim());
  const profileIdRef = useRef(profileId);
  profileIdRef.current = profileId;
  const subtitleKeyRef = useRef(subtitleKey);
  subtitleKeyRef.current = subtitleKey;
  const [subTracks, setSubTracks] = useState<any[]>([]);
  const [subListNote, setSubListNote] = useState("");
  const [activeSub, setActiveSub] = useState(-1);
  const [subDelay, setSubDelay] = useState(0);
  const [burnInTracks, setBurnInTracks] = useState<any[]>([]);
  const audioTracks = normalizeAudioTracks(session?.audio_tracks, session?.selected_audio_stream_id);
  const activeAudioId =
    String(session?.selected_audio_stream_id || "").trim() ||
    audioTracks.find((track) => track.selected)?.id ||
    "";
  const [audioPreparingId, setAudioPreparingId] = useState("");
  const [audioError, setAudioError] = useState("");
  const audioSwitchSeqRef = useRef(0);
  const audioPollTimerRef = useRef<any>(null);
  const audioRestoredRef = useRef("");
  const pendingHlsAudioTrackRef = useRef<AudioTrack | null>(null);

  const clearAudioPoll = useCallback(() => {
    if (audioPollTimerRef.current) {
      window.clearTimeout(audioPollTimerRef.current);
      audioPollTimerRef.current = null;
    }
  }, []);

  useEffect(() => () => clearAudioPoll(), [clearAudioPoll]);

  useEffect(() => {
    clearAudioPoll();
    setAudioPreparingId("");
    setAudioError("");
    pendingHlsAudioTrackRef.current = null;
  }, [session?.session_id, clearAudioPoll]);

  const showKey = watchShowKey(session);
  const showKeyRef = useRef(showKey);
  showKeyRef.current = showKey;

  const resetAutoplayStreak = useCallback(() => {
    userInteractedRef.current = true;
    autoplayStreakRef.current = 0;
    setAutoplayStreak(0);
    const memberId = profileIdRef.current || String(watchProfileId() || "").trim();
    persistAutoplayStreak(memberId, showKeyRef.current, 0);
  }, []);

  useEffect(() => {
    let cancelled = false;
    loadAuthSnapshot()
      .then((snap: any) => {
        if (cancelled) return;
        const nextId = String(snap?.user?.id ?? "").trim();
        setProfileId(nextId);
        setPlaybackPrefs(playbackPrefsFromSnap(snap));
      })
      .catch(() => {})
      .finally(() => {
        if (!cancelled) setPlaybackPrefsLoaded(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!session || session.media_type !== "episode") return;
    const memberId = profileIdRef.current || String(watchProfileId() || "").trim();
    if (userInteractedRef.current) {
      persistAutoplayStreak(memberId, showKey, 0);
      return;
    }
    if (location.state?.autoplayed) {
      const fromState = Math.max(0, Math.floor(Number(location.state?.autoplayStreak) || 0));
      const resolved = fromState > 0 ? fromState : loadAutoplayStreak(memberId, showKey);
      autoplayStreakRef.current = resolved;
      setAutoplayStreak(resolved);
      persistAutoplayStreak(memberId, showKey, resolved);
    } else {
      autoplayStreakRef.current = 0;
      setAutoplayStreak(0);
      persistAutoplayStreak(memberId, showKey, 0);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- sync streak when loaded episode changes
  }, [session?.rating_key, session?.media_type, profileId, showKey]);

  useEffect(() => {
    setSubDelay(0);
    if (!subtitleKey) return undefined;
    let cancelled = false;
    getMyTitlePrefs(subtitleKey)
      .then((prefs) => {
        if (cancelled) return;
        if (typeof prefs?.subtitle_delay_s === "number") {
          setSubDelay(clampSubtitleDelay(prefs.subtitle_delay_s));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [profileId, subtitleKey]);

  const handleSubDelayChange = useCallback((value: number) => {
    const next = clampSubtitleDelay(value);
    setSubDelay(next);
    const key = subtitleKeyRef.current;
    if (key) void putMyTitlePrefs(key, { subtitle_delay_s: next }).catch(() => {});
  }, []);

  const stepSubDelay = useCallback((delta: number) => {
    setSubDelay((prev) => {
      const next = clampSubtitleDelay(stepSubtitleDelay(prev, delta));
      const key = subtitleKeyRef.current;
      if (key) void putMyTitlePrefs(key, { subtitle_delay_s: next }).catch(() => {});
      return next;
    });
  }, []);
  const activeSubTrack = subTracks.find((track) => track.index === activeSub) || null;
  const activeBurnIn = burnInTracks.find((track) => track.index === activeSub) || null;
  const subs = useSubtitleCues(activeBurnIn ? "" : activeSubTrack?.proxyUrl || "");
  const subPresentation = resolveSubtitlePresentation({
    softTrackSelected: Boolean(activeSubTrack?.proxyUrl) && !activeBurnIn,
    softTrackReady: subs.state === "ready",
    burnInSelected: Boolean(activeBurnIn),
  });
  /** Absolute title seconds (includes 0-based seek origin) so delay/sync match the picture. */
  const getSubtitleTimeSec = useCallback(() => {
    const video = videoRef.current;
    if (!video) return Number.NaN;
    return (
      playheadMsFromMedia({
        currentTimeSec: video.currentTime || 0,
        originMs: seekTimelineOriginRef.current,
      }) / 1000
    );
  }, []);

  useEffect(() => {
    if (session?.engine) setActiveSub(-1);
  }, [session?.engine, session?.session_id]);

  // Engine sessions carry their own WebVTT renditions (DEFAULT=YES in the
  // master playlist), which Safari/iPad paints natively. When the member picks
  // a soft track (overlay) or burn-in, silence the native renditions and keep
  // them silenced, or both draw at once (one top, one bottom).
  useEffect(() => {
    // Only when another system draws captions; in "off" the engine's own
    // renditions are the caption path and hls.js/the member control them.
    const stacking = subPresentation.mode !== "off" && subPresentation.disableAllNative;
    if (!session?.engine || !stacking) return undefined;
    const video = videoRef.current;
    if (!video) return undefined;
    const silence = () => {
      const hls = hlsRef.current;
      if (hls && typeof hls.subtitleTrack === "number" && hls.subtitleTrack !== -1) {
        hls.subtitleTrack = -1;
      }
      silenceNativeTextTracks(video);
    };
    silence();
    const tracks = video.textTracks;
    tracks?.addEventListener?.("addtrack", silence);
    tracks?.addEventListener?.("change", silence);
    video.addEventListener("loadedmetadata", silence);
    video.addEventListener("playing", silence);
    return () => {
      tracks?.removeEventListener?.("addtrack", silence);
      tracks?.removeEventListener?.("change", silence);
      video.removeEventListener("loadedmetadata", silence);
      video.removeEventListener("playing", silence);
    };
  }, [
    session?.engine,
    session?.session_id,
    subPresentation.mode,
    subPresentation.disableAllNative,
    activeSub,
    seekEpoch,
  ]);

  useEffect(() => {
    if (session?.engine) return undefined;
    const video = videoRef.current;
    const hls = hlsRef.current;
    if (hls && typeof hls.subtitleTrack === "number") {
      hls.subtitleTrack = -1;
    }
    if (subPresentation.disableAllNative) silenceNativeTextTracks(video);
    return undefined;
  }, [
    subPresentation.disableAllNative,
    activeSub,
    seekEpoch,
    session?.engine,
    session?.stream_url,
  ]);

  useEffect(() => {
    setActiveSub(-1);
    setSubTracks([]);
    setBurnInTracks([]);
    setSubListNote("");
    setSubSearch(SUBTITLE_SEARCH_IDLE);
    if (!subtitleKey) return undefined;
    let cancelled = false;
    subChosenRef.current = false;
    // A file someone chose while this list was loading stays chosen.
    const superseded = () => cancelled || subChosenRef.current;
    (async () => {
      try {
        const listed = await getLibraryItemSubtitles(subtitleKey);
        if (superseded()) return;
        const preferred = listed?.preferred_languages || ["en"];
        let downloaded = null;
        let downloadMessage = "";
        const first = resolvePlaySubtitleTracks({
          listedStreams: listed?.streams,
          preferredLanguages: preferred,
        });
        if (first.needsFetch) {
          setSubListNote("Finding subtitles…");
          try {
            const result = await downloadLibraryItemSubtitles(subtitleKey);
            if (superseded()) return;
            downloadMessage = String(result?.message || "");
            downloaded = Array.isArray(result?.streams) ? result.streams : [];
            if (result?.ok && !downloaded.length) {
              const refreshed = await getLibraryItemSubtitles(subtitleKey);
              if (superseded()) return;
              downloaded = refreshed?.streams ?? [];
            }
          } catch {
            downloadMessage = "Plex couldn’t find text captions for this title.";
          }
        }
        if (superseded()) return;
        const resolved = resolvePlaySubtitleTracks({
          listedStreams: listed?.streams,
          downloadedStreams: downloaded,
          preferredLanguages: preferred,
        });
        setSubTracks(resolved.tracks);
        setBurnInTracks(resolved.burnInTracks);
        const defaultIndex = playCaptionsDefaultIndex({
          resolved,
          titleLanguage: listed?.title_language,
          householdLanguage: listed?.household_language,
          preferredLanguages: preferred,
        });
        if (defaultIndex !== -1 && !sessionRef.current?.engine) setActiveSub(defaultIndex);
        if (resolved.empty && !resolved.burnInTracks.length) {
          setSubListNote(
            downloadMessage ||
              (listed?.ok === false
                ? listed?.message || ""
                : listed?.streams?.length
                  ? SUBTITLE_NO_TEXT_TRACKS
                  : SUBTITLE_EMPTY_TRACKS),
          );
        } else {
          setSubListNote("");
        }
      } catch {
        if (!superseded()) setSubListNote("Couldn’t read subtitle tracks for this title.");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [subtitleKey]);

  function selectSubtitle(track: any) {
    const current = sessionRef.current;
    const offsetMs = displayedPlayheadMs();
    const wasBurnIn = Boolean(activeBurnIn);
    if (!track || track.index === -1) {
      setActiveSub(-1);
      if (wasBurnIn && current?.session_id) {
        void restartPlaybackCaptions(null, offsetMs);
      }
      return;
    }
    if (track.burnIn) {
      if (activeBurnIn?.id === track.id) return;
      setActiveSub(track.index);
      setSubDelay(0);
      if (current?.session_id) {
        void restartPlaybackCaptions(track.id, offsetMs);
      }
      return;
    }
    if (!track.renderable) return;
    setActiveSub(track.index);
    if (wasBurnIn) {
      setSubDelay(0);
      const key = subtitleKeyRef.current;
      if (key) {
        void getMyTitlePrefs(key)
          .then((prefs) => {
            if (typeof prefs?.subtitle_delay_s === "number") {
              setSubDelay(clampSubtitleDelay(prefs.subtitle_delay_s));
            }
          })
          .catch(() => {});
      }
      if (current?.session_id) {
        void restartPlaybackCaptions(null, offsetMs);
      }
    }
  }

  // Getting a chosen file takes a while: switch from where the film is by then.
  const selectSubtitleRef = useRef(selectSubtitle);
  selectSubtitleRef.current = selectSubtitle;

  useEffect(() => {
    const syncViewport = () => {
      setPhone(isPhonePlayViewport());
      setCompact(isCompactPlayViewport());
      setCuratorSheet(isWatchCuratorSheetViewport());
    };
    const onResize = () => syncViewport();
    window.addEventListener("resize", onResize);
    window.addEventListener("orientationchange", onResize);
    setPipSupported(hasNativePipSupport(videoRef.current, document));
    syncViewport();
    return () => {
      window.removeEventListener("resize", onResize);
      window.removeEventListener("orientationchange", onResize);
      if (seekRestartTimerRef.current) {
        window.clearTimeout(seekRestartTimerRef.current);
        seekRestartTimerRef.current = null;
      }
      if (seekPaintTimerRef.current) {
        window.clearTimeout(seekPaintTimerRef.current);
        seekPaintTimerRef.current = null;
      }
      scrubCommitRef.current?.cancel();
    };
  }, []);

  const isHoldingResume = useCallback((sessionId?: string | null) => {
    const hold = resumeHoldRef.current;
    if (!hold) return false;
    return !sessionId || hold.sessionId === String(sessionId);
  }, []);

  const releaseResumeHold = useCallback(() => {
    const cancel = cancelResumeHoldRef.current;
    cancelResumeHoldRef.current = null;
    resumeHoldRef.current = null;
    cancel?.();
  }, []);

  const stopSession = useCallback(
    async (extra = {}) => {
      const current = sessionRef.current;
      if (!current?.session_id) return;
      // Clear synchronously before awaiting so unmount / pagehide cleanup
      // never fires a duplicate /progress + /stop for the same session.
      sessionRef.current = null;
      const video = videoRef.current;
      const explicitTimeMs = (extra as any).time_ms;
      const holding = explicitTimeMs == null && (isHoldingResume(current.session_id) || resumeOpenRef.current);
      releaseResumeHold();
      try {
        const timeMs =
          explicitTimeMs ??
          finishedAtRef.current ??
          playheadMsFromMedia({
            currentTimeSec: video?.currentTime || 0,
            originMs: seekTimelineOriginRef.current,
          });
        const reportedDurationMs =
          (extra as any).duration_ms ??
          (Number(current.duration_ms) ||
            durationMs ||
            Math.round((Number.isFinite(video?.duration) ? video.duration : 0) * 1000));
        if (current.engine) {
          // While waiting for a growing remux to reach the saved resume point (or
          // before the user chooses Resume vs Start over), video.currentTime is 0.
          // Do not overwrite the saved view_offset_ms on teardown.
          await stopEnginePlayback(
            current.session_id,
            holding ? {} : { time_ms: timeMs, duration_ms: reportedDurationMs },
          );
        } else {
          await stopLibraryPlayback(current.session_id, {
            time_ms: holding ? Number(current.view_offset_ms) || timeMs : timeMs,
            duration_ms: reportedDurationMs,
          });
        }
        if (!holding) {
          rememberPlayedProgress(current, timeMs, durationMs);
        }
      } catch {
        // Best-effort — unmount / hide still tears down local state.
      }
    },
    [isHoldingResume, releaseResumeHold],
  );

  useEffect(() => {
    if (!session?.engine || resumeOpen) {
      cancelResumeHoldRef.current?.();
      cancelResumeHoldRef.current = null;
      if (!session?.engine) resumeHoldRef.current = null;
      return undefined;
    }
    const target = Number(session.view_offset_ms) || 0;
    const originMs = Number(session.start_offset_ms) || 0;
    const sessionId = String(session.session_id || "");
    const alreadyAtResume = originMs > 0 && Math.abs(target - originMs) <= 15_000;
    if (target < 1500 || !sessionId || alreadyAtResume) {
      releaseResumeHold();
      return undefined;
    }
    const video = videoRef.current;
    if (!video) {
      resumeHoldRef.current = { sessionId, targetMs: target };
      return undefined;
    }
    // Playlist time: the playlist begins at start_offset_ms on the title's timeline.
    const targetSec = playerStartPositionSec(session) || 0;
    const knownDurationSec =
      Number(session.duration_ms) > originMs ? (Number(session.duration_ms) - originMs) / 1000 : null;
    // The engine's remux writes a growing (event) playlist. A seek past what it
    // has written so far is clamped to its end, so a resume at 40 minutes could
    // land minutes early. Hold the picture until the playlist reaches the
    // resume point (or finishes / stalls / times out), then seek
    // (e2e/playback-fixtures.spec.ts, subtitle sync).
    resumeHoldRef.current = { sessionId, targetMs: target };
    let done = false;
    const startedAt = Date.now();
    let lastGrowthAt = startedAt;
    let bestSeekableEnd = -1;
    const events = ["loadedmetadata", "durationchange", "progress", "timeupdate"];
    const readSeekableEnd = (): number | null => {
      const ranges = video.seekable;
      if (!ranges || !ranges.length) return null;
      const end = ranges.end(ranges.length - 1);
      return Number.isFinite(end) ? end : null;
    };
    const isPlaylistEnded = (seekableEndSec: number | null): boolean => {
      if (video.ended) return true;
      const hls = hlsRef.current;
      const idx =
        hls && typeof hls.currentLevel === "number" && hls.currentLevel >= 0 ? hls.currentLevel : 0;
      const details = hls?.levels?.[idx]?.details;
      if (details && details.live === false) return true;
      const isHls = String(session?.stream_url || "").includes(".m3u8");
      if (!isHls && !hls && seekableEndSec != null && seekableEndSec > 0) return true;
      return false;
    };
    let timerId: number | null = null;
    const stopListeners = () => {
      done = true;
      for (const name of events) video.removeEventListener(name, apply);
      if (timerId != null) {
        window.clearInterval(timerId);
        timerId = null;
      }
      if (cancelResumeHoldRef.current === stopListeners) {
        cancelResumeHoldRef.current = null;
      }
    };
    cancelResumeHoldRef.current = stopListeners;
    function apply() {
      if (done) return;
      const now = Date.now();
      const seekableEndSec = readSeekableEnd();
      if (seekableEndSec != null && seekableEndSec > bestSeekableEnd + 0.05) {
        bestSeekableEnd = seekableEndSec;
        lastGrowthAt = now;
      }
      const decision = evaluateEngineResumeHold({
        targetSec,
        seekableEndSec,
        playlistEnded: isPlaylistEnded(seekableEndSec),
        durationSec: knownDurationSec,
        stalledMs: now - lastGrowthAt,
        elapsedMs: now - startedAt,
      });
      if (decision.action === "hold") {
        if (video.readyState >= 1 && !video.paused) video.pause();
        return;
      }
      if (decision.reason === "covered" && video.readyState < 1) {
        return;
      }
      stopListeners();
      resumeHoldRef.current = null;
      if (decision.seekToSec > 0 || decision.reason === "covered") {
        try {
          video.currentTime = decision.seekToSec;
        } catch {
          // Rare: browser rejects seek before metadata; let playback continue.
        }
        setNowMs(
          playheadMsFromMedia({
            currentTimeSec: decision.seekToSec,
            originMs: seekTimelineOriginRef.current,
          }),
        );
      }
      if (filmHeldRef.current) return;
      void video.play().catch(() => {});
    }
    for (const name of events) video.addEventListener(name, apply);
    timerId = window.setInterval(apply, 500);
    apply();
    return stopListeners;
  }, [
    releaseResumeHold,
    resumeOpen,
    session?.duration_ms,
    session?.engine,
    session?.session_id,
    session?.start_offset_ms,
    session?.stream_url,
    session?.view_offset_ms,
  ]);

  const applyEngineFallback = useCallback(
    (next: any) => {
      releaseResumeHold();
      if (!next?.stream_url) {
        setError("This title couldn’t start in Projectionist.");
        setStatus("error");
        return;
      }
      sessionRef.current = next;
      seekTimelineOriginRef.current = 0;
      seekCommittedMsRef.current = null;
      setSeekEpoch(0);
      setSession(next);
      setDurationMs(Number(next.duration_ms) || 0);
      setNowMs(Number(next.view_offset_ms) || 0);
      setError("");
      setStatus("ready");
    },
    [releaseResumeHold],
  );

  const tryFrameNotedRef = useRef("");
  const noteTryFrame = useCallback(async (arrived: boolean) => {
    const current = sessionRef.current;
    if (!current?.engine || current.plan !== "try" || !current.session_id) return;
    if (tryFrameNotedRef.current === current.session_id) return;
    tryFrameNotedRef.current = current.session_id;
    try {
      await reportEngineFirstFrame(current.session_id, arrived);
    } catch {
      // The next plan keeps the last record that did land.
    }
  }, []);

  const engineClock = useCallback(
    (fatalError = "") => {
      const current = sessionRef.current;
      const video = videoRef.current;
      const sessionId = String(current?.session_id || "");
      if (!fatalError && isHoldingResume(sessionId)) {
        return { fallback: false, reason: "" };
      }
      const now = Date.now();
      const loaded = Number(hlsRef.current?.__bytesLoaded || 0);
      const bufferedEnd = readVideoBufferedEnd(video);
      if (sessionId && engineClockSessionRef.current !== sessionId) {
        engineClockSessionRef.current = sessionId;
        engineCreatedAtRef.current = now;
        engineReadyAtRef.current = 0;
        engineProgressRef.current = { bytes: 0, buffered: 0, playhead: -1, changedAt: now };
      }
      const phase = String(current?.state || "");
      if (phase === "preparing" || phase === "starting") {
        engineProgressRef.current.changedAt = now;
      } else if (phase === "ready" && !engineReadyAtRef.current) {
        engineReadyAtRef.current = now;
        engineProgressRef.current = {
          bytes: loaded,
          buffered: bufferedEnd,
          playhead: -1,
          changedAt: now,
        };
      }
      const progress = engineProgressRef.current;
      const playhead = Number(video?.currentTime);
      const playheadSeconds = Number.isFinite(playhead) ? playhead : 0;
      const bytesMoved = loaded > progress.bytes;
      const bufferedMoved = bufferedEnd > progress.buffered + 0.05;
      const playheadMoved =
        progress.playhead >= 0 && Math.abs(playheadSeconds - progress.playhead) > 0.05;
      if (progress.playhead < 0 || bytesMoved || bufferedMoved || playheadMoved) {
        progress.changedAt = now;
      }
      progress.bytes = loaded;
      progress.buffered = bufferedEnd;
      progress.playhead = playheadSeconds;
      return enginePlaybackClock({
        state: phase,
        sinceCreatedMs: engineCreatedAtRef.current ? now - engineCreatedAtRef.current : 0,
        sinceReadyMs: engineReadyAtRef.current ? now - engineReadyAtRef.current : 0,
        videoWidth: video?.videoWidth || 0,
        readyState: video?.readyState || 0,
        fatalError,
        segmentBytes: loaded,
        bufferedSeconds: bufferedEnd,
        playheadSeconds,
        quietMs: now - progress.changedAt,
      });
    },
    [isHoldingResume],
  );

  const runEngineFirstFrameFallback = useCallback(
    async (decision: { fallback?: boolean; reason?: string }) => {
      if (engineFallbackRef.current || pictureHoldRef.current) return;
      const current = sessionRef.current;
      if (!current?.engine || !current.session_id) return;
      if (!decision?.fallback || !decision.reason) return;
      if (current.native) {
        // Native Play stays in its session: the player recovers inside it.
        recoverNoPictureRef.current();
        return;
      }
      engineFallbackRef.current = true;
      void noteTryFrame(false);
      // Record why, on the engine session, before the engine is stopped.
      markFallback(playLogRef.current, String(decision.reason || ""));
      const result = await settleEngineFirstFrame({
        reason: decision.reason,
        retried: false,
        stopEngine: () =>
          stopEnginePlayback(current.session_id, { reason: String(decision.reason || "") }),
        // Plex starts where the engine session started: 0 after Start over (or a
        // fresh title), otherwise Plex's saved resume point.
        startLibrary: async () =>
          startLibraryPlayback(key, {
            startOver: !(Number(current.view_offset_ms) > 0),
            rec: recRef.current,
            profile: await detectBrowserPlaybackProfile(),
            parentSessionId: current.session_id,
          }),
      });
      if (sessionRef.current !== current) return;
      applyEngineFallback(result.session);
    },
    [applyEngineFallback, key, noteTryFrame],
  );

  useEffect(() => {
    const attached = Boolean(
      session?.engine && session.stream_url && !resumeOpen && !filmCovered && !ended,
    );
    if (!attached) return undefined;
    const sessionId = String(session?.session_id || "");
    const effectNow = Date.now();
    const initialLoaded = Number(hlsRef.current?.__bytesLoaded || 0);
    const initialBuffered = readVideoBufferedEnd(videoRef.current);
    if (sessionId && engineClockSessionRef.current !== sessionId) {
      engineClockSessionRef.current = sessionId;
      engineCreatedAtRef.current = effectNow;
      engineReadyAtRef.current = session?.state === "ready" ? effectNow : 0;
      engineProgressRef.current = {
        bytes: initialLoaded,
        buffered: initialBuffered,
        playhead: -1,
        changedAt: effectNow,
      };
    } else if (session?.state === "ready" && !engineReadyAtRef.current) {
      engineReadyAtRef.current = effectNow;
      engineProgressRef.current = {
        bytes: initialLoaded,
        buffered: initialBuffered,
        playhead: -1,
        changedAt: effectNow,
      };
    }
    let watched: any = null;
    let polling = false;
    const onVideoError = () => {
      const video = videoRef.current;
      void runEngineFirstFrameFallback(engineClock(video?.error?.message || "video error"));
    };
    const look = async () => {
      if (polling) return;
      polling = true;
      try {
        const current = sessionRef.current;
        if (
          current?.engine &&
          (current.state === "preparing" || current.state === "starting") &&
          current.session_id
        ) {
          try {
            const fresh = await readEnginePlayback(current.session_id);
            const next = String(fresh?.state || "");
            if (
              next &&
              sessionRef.current?.session_id === current.session_id &&
              next !== current.state
            ) {
              const nextStreamUrl = fresh.playlist_url || fresh.master_url || sessionRef.current.stream_url;
              if (next === "ready" && !engineReadyAtRef.current) {
                const readyNow = Date.now();
                engineReadyAtRef.current = readyNow;
                engineProgressRef.current = {
                  bytes: Number(hlsRef.current?.__bytesLoaded || 0),
                  buffered: readVideoBufferedEnd(videoRef.current),
                  playhead: -1,
                  changedAt: readyNow,
                };
              }
              const begins = streamBegins(sessionRef.current, fresh);
              if ("start_offset_ms" in begins) seekTimelineOriginRef.current = begins.start_offset_ms;
              sessionRef.current = {
                ...sessionRef.current,
                ...begins,
                state: next,
                error: fresh.error ?? "",
                stream_url: nextStreamUrl,
                quality: fresh.quality ?? sessionRef.current.quality,
              };
              setSession((prev: any) =>
                prev && prev.session_id === current.session_id
                  ? {
                      ...prev,
                      ...begins,
                      state: next,
                      error: fresh.error ?? "",
                      stream_url: fresh.playlist_url || fresh.master_url || prev.stream_url,
                      quality: fresh.quality ?? prev.quality,
                    }
                  : prev,
              );
            }
          } catch {
            // The 30 second cap still ends a session the server stopped answering.
          }
        }
        const video = videoRef.current;
        if (video && watched !== video) {
          watched?.removeEventListener?.("error", onVideoError);
          watched = video;
          video.addEventListener("error", onVideoError);
        }
        const decision = engineClock();
        if (Number(video?.videoWidth) > 0 && Number(video?.readyState) >= 2) {
          void noteTryFrame(true);
        }
        if (decision.fallback) void runEngineFirstFrameFallback(decision);
      } finally {
        polling = false;
      }
    };
    void look();
    const timer = window.setInterval(() => {
      void look();
    }, 500);
    // While the stream is being made, ask more often: every wait here is a wait to see the film.
    const startingTimer = window.setInterval(() => {
      const state = sessionRef.current?.state;
      if (state === "preparing" || state === "starting") void look();
    }, STARTING_POLL_MS);
    return () => {
      window.clearInterval(timer);
      window.clearInterval(startingTimer);
      watched?.removeEventListener?.("error", onVideoError);
    };
  }, [
    ended,
    engineClock,
    filmCovered,
    noteTryFrame,
    resumeOpen,
    runEngineFirstFrameFallback,
    session?.engine,
    session?.session_id,
    session?.stream_url,
  ]);

  const nativeFailingRef = useRef(false);
  const copyGoneAtRef = useRef(0);

  // The next look measures quiet time from here, not from before the reload.
  const restartEngineClock = useCallback((ready: boolean) => {
    const now = Date.now();
    engineCreatedAtRef.current = now;
    engineReadyAtRef.current = ready ? now : 0;
    engineProgressRef.current = { bytes: 0, buffered: 0, playhead: -1, changedAt: now };
  }, []);

  /** The curator panel no longer covers a film that was starting: let it start. */
  const uncoverStart = useCallback(() => {
    setCuratorHoldsStart(false);
    // The wait starts now: the time behind the panel is not a slow start.
    noPictureRecoveryRef.current.reset();
    restartEngineClock(sessionRef.current?.state === "ready");
    setWaitSince(Date.now());
  }, [restartEngineClock]);

  // Turning a phone or widening the window puts the panel beside the film.
  useEffect(() => {
    if (curatorHoldsStart && !curatorSheet) uncoverStart();
  }, [curatorHoldsStart, curatorSheet, uncoverStart]);

  /** "Try again" on the warm-up screen: a stuck session is rebuilt where it was. */
  const tryAgain = () => {
    const current = sessionRef.current;
    if (!current?.native || (current.state !== "ready" && current.state !== "playing")) {
      void begin({ startOver: true });
      return;
    }
    noPictureRecoveryRef.current.reset();
    noPictureStepAtRef.current = Date.now();
    setStartTrouble("");
    setChoicesHeld(false);
    setWaitSince(Date.now());
    restartEngineClock(true);
    setSeekEpoch((epoch) => epoch + 1);
  };

  /** Ready on the server, no picture here, and nothing moving: see lib/noPictureRecovery. */
  recoverNoPictureRef.current = () => {
    const current = sessionRef.current;
    if (!current?.native || !current.session_id || nativeFailingRef.current) return;
    // The server's own watchdog covers a session that isn't ready.
    if (current.state === "preparing" || current.state === "starting") return;
    // Taking the old source away raises an error event of its own.
    if (Date.now() - noPictureStepAtRef.current < 3000) return;
    if (document.hidden) {
      // Browsers stop video in the background on purpose: start counting when it is back.
      restartEngineClock(true);
      return;
    }
    noPictureStepAtRef.current = Date.now();
    const step = noPictureRecoveryRef.current.next(String(current.session_id));
    if (!step) return;
    noteLogError("no_picture", {
      step,
      ...describeMediaElement(videoRef.current, Number(hlsRef.current?.__bytesLoaded || 0)),
    });
    if (step === "rebuild") {
      restartEngineClock(true);
      setSeekEpoch((epoch) => epoch + 1);
      return;
    }
    const giveUp = () => {
      setStartTrouble(noPictureMessage(navigator));
      setChoicesHeld(false);
    };
    if (step === "give_up") {
      giveUp();
      return;
    }
    nativeFailingRef.current = true;
    const sessionId = String(current.session_id);
    const at = Math.max(0, Number(current.view_offset_ms) || Number(current.start_offset_ms) || 0);
    void failNativePlayback(sessionId, at, "no_picture")
      .then((raw) => {
        if (String(sessionRef.current?.session_id || "") !== sessionId) return;
        const next: any = { ...sessionRef.current, ...(reshapeSession(raw) || raw), view_offset_ms: at };
        seekTimelineOriginRef.current = Number(next.start_offset_ms) || 0;
        sessionRef.current = next;
        setSession(next);
        restartEngineClock(next.state === "ready" || next.state === "playing");
        setSeekEpoch((epoch) => epoch + 1);
      })
      .catch(() => {
        // No other way to play it, or the server didn't answer.
        if (String(sessionRef.current?.session_id || "") !== sessionId) return;
        noPictureRecoveryRef.current.next(sessionId);
        giveUp();
      })
      .finally(() => {
        nativeFailingRef.current = false;
      });
  };

  const nativeHlsErrorRef = useRef<(data: any) => boolean>(() => false);
  /** Native Play: the session moves down its chain when this player can't play what it made. */
  const handleNativeHlsError = useCallback((data: any) => nativeHlsErrorRef.current(data), []);

  const handleEngineHlsError = useCallback(
    (data: any) => {
      if (handleNativeHlsError(data)) return true;
      if (
        !data?.fatal ||
        !sessionRef.current?.engine ||
        engineFallbackRef.current ||
        pictureHoldRef.current
      ) {
        return false;
      }
      const decision = engineClock(String(data.details || data.type || "playback error"));
      if (!decision.fallback) return false;
      void runEngineFirstFrameFallback(decision);
      return true;
    },
    [engineClock, handleNativeHlsError, runEngineFirstFrameFallback],
  );

  useEffect(() => {
    // A native session closes when its player goes quiet, like a Plex one: a paused
    // player with everything buffered asks for nothing, so it says it is still here.
    const quiet = Boolean(session?.engine && !session?.native);
    if (status !== "paused" || !session?.session_id || quiet) return undefined;
    const id = window.setInterval(() => {
      const current = sessionRef.current;
      if (!current?.session_id || (current.engine && !current.native)) return;
      void pingLibraryPlayback(current.session_id).catch(() => {});
    }, 25_000);
    return () => window.clearInterval(id);
  }, [status, session?.session_id, session?.engine, session?.native]);

  useEffect(() => {
    if (!waitSince || filmCovered || pictureOn) return undefined;
    const id = window.setInterval(() => setWaitTick((n) => n + 1), 1000);
    return () => window.clearInterval(id);
  }, [filmCovered, waitSince, pictureOn]);

  useEffect(() => {
    if (!filmCovered || !session?.engine || !session?.session_id) return undefined;
    const sessionId = String(session.session_id);
    let stopped = false;
    const look = async () => {
      try {
        const fresh = await readEnginePlayback(sessionId);
        if (stopped || !fresh) return;
        const merge = (prev: any) => {
          if (!prev || prev.session_id !== sessionId) return prev;
          return {
            ...prev,
            state: fresh.state ?? prev.state,
            error: fresh.error ?? prev.error,
            step: fresh.step ?? prev.step,
            plan: fresh.plan ?? prev.plan,
            reason: fresh.reason ?? prev.reason,
            poster_url: fresh.poster_url || prev.poster_url,
            backdrop_url: fresh.backdrop_url || prev.backdrop_url,
            stream_url: fresh.stream_url || fresh.master_url || prev.stream_url,
            ...streamBegins(prev, fresh),
          };
        };
        const begins = streamBegins(sessionRef.current, fresh);
        if ("start_offset_ms" in begins) seekTimelineOriginRef.current = begins.start_offset_ms;
        sessionRef.current = merge(sessionRef.current);
        setSession(merge);
      } catch {
        // The film is still covered. The next look tries again.
      }
    };
    void look();
    const id = window.setInterval(() => void look(), 1000);
    return () => {
      stopped = true;
      window.clearInterval(id);
    };
  }, [filmCovered, session?.engine, session?.session_id]);

  // The server gave up before the first picture: say so now, not after a long wait.
  // Behind a pre-roll or the curator panel this waits until the film is uncovered.
  const startDied =
    Boolean(session?.native) && session?.state === "stopped" && !pictureOn && !filmCovered && !resumeOpen && !ended;
  useEffect(() => {
    if (!startDied) return;
    const dead = sessionRef.current;
    retryFromStartRef.current = !(Number(dead?.view_offset_ms) > 0);
    sessionRef.current = null;
    setSession(null);
    setError(String(dead?.error || "") || "We can't play this right now. Try again in a moment.");
    setStatus("error");
  }, [startDied]);

  const noteLogError = useCallback((reason: string, extra: Record<string, string | number | boolean> = {}) => {
    try {
      playLogRef.current?.mark("error", null, { reason: String(reason || "").slice(0, 200), ...extra });
    } catch {
      // never disturb playback
    }
  }, []);

  const handlePlayerStatus = useCallback((next: any) => {
    setStatus(next);
    if (next === "playing") {
      if (centerTimerRef.current) {
        window.clearTimeout(centerTimerRef.current);
        centerTimerRef.current = null;
      }
      setCenterPlayOn(false);
    } else if (next === "paused" && !osdOpenRef.current) {
      const hold = centerPlayHoldAfterOsdHide({ paused: true });
      setCenterPlayOn(hold.visible);
      if (centerTimerRef.current) window.clearTimeout(centerTimerRef.current);
      if (hold.hideAfterMs > 0) {
        centerTimerRef.current = window.setTimeout(() => setCenterPlayOn(false), hold.hideAfterMs);
      }
    }
    if (next === "playing") {
      // Manifest "ready" is not a frame. A seek hold clears only from onPictureReady.
      if (pictureHoldRef.current) return;
      setSeeking(false);
      if (!seekFailedRef.current) setError("");
    } else if (next === "error") {
      noteLogError("player");
      if (pictureHoldRef.current && seekReloadArmedRef.current) {
        void failSeekRef.current(SEEK_FAILED_MESSAGE);
        return;
      }
      if (!pictureHoldRef.current) {
        setSeeking(false);
        setError((prev) => prev || "Playback stalled. Try Resume, refresh, or Open in Plex.");
      }
    }
  }, [noteLogError]);

  const onOsdVisibility = useCallback((open: any) => {
    osdOpenRef.current = open;
    setOsdOpen(open);
    if (open) {
      if (centerTimerRef.current) {
        window.clearTimeout(centerTimerRef.current);
        centerTimerRef.current = null;
      }
      setCenterPlayOn(true);
      return;
    }
    const video = videoRef.current;
    const paused = Boolean(video && video.paused && !video.ended);
    const hold = centerPlayHoldAfterOsdHide({ paused });
    if (!hold.visible) {
      setCenterPlayOn(false);
      return;
    }
    setCenterPlayOn(true);
    if (centerTimerRef.current) window.clearTimeout(centerTimerRef.current);
    centerTimerRef.current = window.setTimeout(() => setCenterPlayOn(false), hold.hideAfterMs);
  }, []);

  useEffect(
    () => () => {
      if (centerTimerRef.current) window.clearTimeout(centerTimerRef.current);
    },
    [],
  );

  const applyHlsAudioTrack = useCallback((track: AudioTrack, tracks: AudioTrack[]) => {
    const hls = hlsRef.current;
    if (!hls) {
      pendingHlsAudioTrackRef.current = track;
      return;
    }
    const idx = matchHlsAudioTrackIndex(hls.audioTracks, track, tracks);
    if (idx >= 0) {
      hls.audioTrack = idx;
      pendingHlsAudioTrackRef.current = null;
    } else {
      pendingHlsAudioTrackRef.current = track;
    }
  }, []);

  const handleHlsRef = useCallback(
    (hls: any) => {
      hlsRef.current = hls;
      if (!hls || hls.__bytesHook) return;
      hls.__bytesHook = true;
      hls.__bytesLoaded = 0;
      hls.on?.("hlsFragLoaded", (_event: any, data: any) => {
        const stats = data?.frag?.stats || {};
        const amount = Number(stats.total || stats.loaded || 0);
        if (Number.isFinite(amount) && amount > 0) {
          hls.__bytesLoaded = Number(hls.__bytesLoaded || 0) + amount;
        }
      });
      const syncPendingAudio = () => {
        const pending = pendingHlsAudioTrackRef.current;
        const current = sessionRef.current;
        if (!pending || !current?.engine) return;
        const list = normalizeAudioTracks(current.audio_tracks, current.selected_audio_stream_id);
        const idx = matchHlsAudioTrackIndex(hls.audioTracks, pending, list);
        if (idx >= 0) {
          hls.audioTrack = idx;
          pendingHlsAudioTrackRef.current = null;
        }
      };
      hls.on?.("hlsAudioTracksUpdated", syncPendingAudio);
      hls.on?.("hlsManifestParsed", syncPendingAudio);
    },
    [],
  );

  const handleVideoRef = useCallback((el: any) => {
    videoRef.current = el;
    setVideoEl(el || null);
  }, []);

  // One log per playback session. Every call is wrapped: a failure here is dropped.
  const logSessionId = session?.session_id ? String(session.session_id) : "";
  const logSessionEngine = Boolean(session?.engine);
  useEffect(() => {
    if (!logSessionId) return undefined;
    let log: PlayEventLog | null = null;
    let sampleTimer: number | null = null;
    try {
      const meter = createPlayedMeter();
      playMeterRef.current = meter;
      log = createPlayEventLog({
        sessionId: logSessionId,
        ratingKey: String(key || ""),
        path: logSessionEngine ? "engine" : "plex",
        profileId: profileIdRef.current || String(watchProfileId() || "").trim(),
        client: "web",
        post: postPlayEvents,
        beacon: beaconPlayEvents,
        win: window,
        stopDetail: () => ({ played_ms: meter.playedMs() }),
      });
      playLogRef.current = log;
      const pending = pendingPrerollRef.current;
      pendingPrerollRef.current = [];
      for (const item of pending) {
        try {
          log.mark(item.kind, null, item.detail);
        } catch {
          // dropped
        }
      }
      const active = log;
      sampleTimer = window.setInterval(() => {
        try {
          const detail: Record<string, number | boolean> = { sample: true, played_ms: meter.playedMs() };
          const quality = videoRef.current?.getVideoPlaybackQuality?.();
          if (quality && Number.isFinite(quality.droppedVideoFrames)) {
            detail.dropped = quality.droppedVideoFrames;
          }
          const bw = Number(hlsRef.current?.bandwidthEstimate);
          if (Number.isFinite(bw) && bw > 0) detail.bw = Math.round(bw);
          active.mark("quality", null, detail);
        } catch {
          // never disturb playback
        }
      }, 30_000);
    } catch {
      log = null;
      playLogRef.current = null;
    }
    return () => {
      if (sampleTimer != null) window.clearInterval(sampleTimer);
      try {
        log?.close();
      } catch {
        // dropped
      }
      if (playLogRef.current === log) {
        playLogRef.current = null;
        playMeterRef.current = null;
      }
    };
  }, [logSessionId, logSessionEngine, key]);

  // Seek latency, stalls and played time come from the video element's own events.
  useEffect(() => {
    if (!videoEl || !logSessionId) return undefined;
    const meter = playMeterRef.current;
    const tracker = latencyTrackerRef.current!;
    tracker.reset();
    const safe = (fn: () => void) => () => {
      try {
        fn();
      } catch {
        // never disturb playback
      }
    };
    const onPlaying = safe(() => {
      meter?.playing();
      tracker.playing();
    });
    const onWaiting = safe(() => {
      meter?.paused();
      tracker.waiting();
    });
    const onPause = safe(() => meter?.paused());
    const onSeeking = safe(() => {
      meter?.paused();
      tracker.seeking();
    });
    const onSeeked = safe(() => {
      playFrameGateRef.current.noteSeeked();
      tracker.seeked();
      // A skip inside what is already loaded plays on without a "playing" event.
      if (isAdvancing(videoEl)) meter?.playing();
    });
    if (isAdvancing(videoEl)) meter?.playing();
    videoEl.addEventListener("playing", onPlaying);
    videoEl.addEventListener("waiting", onWaiting);
    videoEl.addEventListener("pause", onPause);
    videoEl.addEventListener("ended", onPause);
    videoEl.addEventListener("seeking", onSeeking);
    videoEl.addEventListener("seeked", onSeeked);
    return () => {
      tracker.reset();
      videoEl.removeEventListener("playing", onPlaying);
      videoEl.removeEventListener("waiting", onWaiting);
      videoEl.removeEventListener("pause", onPause);
      videoEl.removeEventListener("ended", onPause);
      videoEl.removeEventListener("seeking", onSeeking);
      videoEl.removeEventListener("seeked", onSeeked);
    };
  }, [videoEl, logSessionId]);

  // When this page last came back from the background: a browser holds a start until then.
  const cameBackAtRef = useRef(0);
  useEffect(() => {
    const note = () => {
      if (!document.hidden) cameBackAtRef.current = Date.now();
    };
    document.addEventListener("visibilitychange", note);
    return () => document.removeEventListener("visibilitychange", note);
  }, []);

  /** First picture of this session: time from the Play press, and whether it landed where asked. */
  const noteLogFirstFrame = useCallback(
    (video: any) => {
      try {
        const current = sessionRef.current;
        const log = playLogRef.current;
        if (!log || !current?.session_id) return;
        const sid = String(current.session_id);
        if ((video?.videoWidth || 0) <= 0) return;
        if (isHoldingResume(sid) || resumeOpenRef.current) return;
        const actualMs = playheadMsFromMedia({
          currentTimeSec: video.currentTime || 0,
          originMs: seekTimelineOriginRef.current,
        });
        const waitedFrom = waitSinceRef.current;
        const claim = playFrameGateRef.current.claim(
          sid,
          waitedFrom,
          Number(current.view_offset_ms) || 0,
          actualMs,
        );
        if (!claim) return;
        const ttff = claim.ttffMs;
        const expectedMs = claim.expectedMs;
        log.mark("first_frame", ttff, {
          ...(isWrongStart({ expectedMs, actualMs }) ? { wrong_start: true } : {}),
          ...(waitedFrom > 0 && (document.hidden || cameBackAtRef.current >= waitedFrom)
            ? { in_background: true }
            : {}),
        });
      } catch {
        // never disturb playback
      }
    },
    [isHoldingResume],
  );


  const markPreroll = useCallback((kind: PlayEventKind, detail: Record<string, string | number | boolean> = {}) => {
    try {
      const log = playLogRef.current;
      if (log) {
        log.mark(kind, null, detail);
        return;
      }
      pendingPrerollRef.current.push({ kind, detail });
    } catch {
      // never disturb playback
    }
  }, []);

  const notePrerollAsk = useCallback(
    (payload: any, { startOver = false, resumed = false }: { startOver?: boolean; resumed?: boolean } = {}) => {
      const kind = String(payload?.media_type || "").toLowerCase();
      if (resumed) {
        markPreroll("preroll_not_asked", { reason: "resumed" });
        return false;
      }
      if (kind && kind !== "movie") {
        markPreroll("preroll_not_asked", { reason: "episode" });
        return false;
      }
      const fromStart = startOver || !Number(payload?.view_offset_ms);
      if (!fromStart) {
        markPreroll("preroll_not_asked", { reason: "resumed" });
        return false;
      }
      if (kind !== "movie") {
        markPreroll("preroll_not_asked", {
          reason: "entry_point",
          from: entryPointName(locationRef.current?.state?.from || locationRef.current?.pathname),
        });
        return false;
      }
      return true;
    },
    [markPreroll],
  );

  const askForPreroll = useCallback(async (left: () => boolean = () => false) => {
    prerollAskRef.current += 1;
    const ask = prerollAskRef.current;
    markPreroll("preroll_asked", { context: "movie" });
    let bumper: any = null;
    try {
      const answer = await fetchPrerollAsk("movie", PREROLL_ASK_TIMEOUT_MS);
      bumper = normalizePrerollPayload(answer.item);
      if (!bumper) {
        markPreroll("preroll_skipped", { reason: prerollSkipReason(answer.reason) });
      }
    } catch {
      markPreroll("preroll_skipped", { reason: "error" });
    }
    // A newer start asks for itself.
    if (left() || ask !== prerollAskRef.current) return;
    prerollPlaceRef.current = 0;
    setPreroll(bumper);
    setPrerollAsking(false);
  }, [markPreroll]);

  const begin = useCallback(
    async ({ startOver = false } = {}) => {
      if (!key || startingRef.current) return;
      const open = sessionRef.current;
      // A Start over is a new start attempt, even when the engine session id is reused.
      if (startOver) playFrameGateRef.current.restart();
      if (startOver && open?.engine && open.session_id && open.stream_url) {
        releaseResumeHold();
        const startedAtOffset = Number(open.start_offset_ms) > 0;
        let restarted: any = {
          ...open,
          view_offset_ms: 0,
          start_offset_ms: 0,
          can_resume: false,
        };
        if (startedAtOffset) {
          try {
            const raw = await setEnginePlaybackQuality(open.session_id, {
              quality: String(open.quality?.current || "original"),
              offsetMs: 0,
            });
            const normalized = reshapeSession(raw);
            restarted = {
              ...open,
              ...(normalized || raw),
              engine: true,
              view_offset_ms: 0,
              start_offset_ms: 0,
              can_resume: false,
              stream_url: raw?.playlist_url || raw?.master_url || normalized?.stream_url || open.stream_url,
            };
            seekTimelineOriginRef.current = 0;
            seekCommittedMsRef.current = 0;
            setSeekEpoch((epoch) => epoch + 1);
          } catch {
            // Fall through to fresh session start below if in-place restart failed.
            restarted = null;
          }
        }
        if (restarted) {
          seekTimelineOriginRef.current = 0;
          sessionRef.current = restarted;
          setPrerollAsking(shouldPlayMoviePreroll(restarted));
          setSession(restarted);
          setResumeOpen(false);
          setEnded(false);
          setError("");
          setNowMs(0);
          rememberPlayedProgress(open, 0, Number(open.duration_ms) || 0);
          void progressEnginePlayback(open.session_id, {
            time_ms: 0,
            duration_ms: Number(open.duration_ms) || 0,
          }).catch(() => {});
          const video = videoRef.current;
          if (video && !startedAtOffset) {
            try {
              video.currentTime = 0;
            } catch {
              // The silent-seek effect sees view_offset_ms 0 and leaves the stream at the start.
            }
          }
          if (notePrerollAsk(open, { startOver: true })) {
            await askForPreroll();
          } else {
            setPreroll(null);
          }
          setStatus("ready");
          return;
        }
      }
      if (!startOver && sessionRef.current?.stream_url) {
        const openSession = sessionRef.current;
        const target = Number(openSession?.view_offset_ms) || 0;
        const originMs = Number(openSession?.start_offset_ms) || 0;
        const alreadyAtResume = originMs > 0 && Math.abs(target - originMs) <= 15_000;
        if (originMs > 0) {
          seekTimelineOriginRef.current = originMs;
        }
        if (openSession?.engine && openSession?.session_id && target >= 1500 && !alreadyAtResume) {
          resumeHoldRef.current = { sessionId: String(openSession.session_id), targetMs: target };
        } else {
          releaseResumeHold();
        }
        // Time to first frame counts from the Resume press, not from when the prompt opened.
        const pressedAt = Date.now();
        waitSinceRef.current = pressedAt;
        setWaitSince(pressedAt);
        setResumeOpen(false);
        setEnded(false);
        setStatus("ready");
        return;
      }
      startingRef.current = true;
      setStartBusy(true);
      // The question came before any stream was opened: the answer goes straight to the wait.
      if (!sessionRef.current) setResumeOpen(false);
      setError("");
      setPictureOn(false);
      startedPlayingRef.current = false;
      setChoicesHeld(false);
      setStartTrouble("");
      noPictureRecoveryRef.current.reset();
      setWaitSince(Date.now());
      setEnded(false);
      setStatus("loading");
      try {
        if (sessionRef.current?.session_id && startOver) {
          const previous = sessionRef.current;
          try {
            if (previous.engine) {
              await stopEnginePlayback(previous.session_id);
            } else {
              await stopLibraryPlayback(previous.session_id, { time_ms: 0 });
            }
            rememberPlayedProgress(previous, 0, Number(previous.duration_ms) || 0);
          } catch {
            // replace the session below
          }
          sessionRef.current = null;
        }
        const featuresData = await getFeatures().catch(() => null);
        if (typeof featuresData?.features?.llm_configured === "boolean") {
          setLlmConfigured(featuresData.features.llm_configured);
        }
        const payload = await chooseWebPlayback({
          features: featuresData,
          openEngine: async () =>
            openEnginePlayback(key, {
              profile: await detectBrowserPlaybackProfile(),
              startOver,
              preroll:
                shouldPlayMoviePreroll(sessionRef.current) &&
                (startOver || !Number(sessionRef.current?.view_offset_ms)),
            }),
          startPlex: async () =>
            startLibraryPlayback(key, {
              startOver,
              profile: await detectBrowserPlaybackProfile(),
            }),
          openNative: async () =>
            (
              await openSession(
                key,
                { startOver, rec: recRef.current, profile: await detectBrowserPlaybackProfile() },
                nativePlaybackTransport,
              )
            ).session,
        });
        sessionRef.current = payload;
        const wantsPreroll = notePrerollAsk(payload, { startOver });
        setPrerollAsking(wantsPreroll);
        setSession(payload);
        seekTimelineOriginRef.current = startOver ? 0 : Number(payload.start_offset_ms) || 0;
        seekCommittedMsRef.current = null;
        setSeekEpoch(0);
        setDurationMs(Number(payload.duration_ms) || 0);
        setNowMs(startOver ? 0 : Number(payload.start_offset_ms) || Number(payload.view_offset_ms) || 0);
        setResumeOpen(false);
        // Movie start-over (or cold start without resume gate) gets a host bumper.
        if (wantsPreroll) {
          await askForPreroll();
        } else {
          setPreroll(null);
        }
        setStatus("ready");
      } catch (err) {
        setError((err as any)?.message || "This title couldn’t start in Projectionist.");
        setStatus("error");
      } finally {
        startingRef.current = false;
        setStartBusy(false);
      }
    },
    [askForPreroll, key, notePrerollAsk, releaseResumeHold],
  );

  useEffect(() => {
    if (!key) return undefined;
    let cancelled = false;
    setWaitSince(Date.now());
    setPictureOn(false);
    (async () => {
      if (cancelled) return;
      const restoring = continueAtMsRef.current != null;
      const intent = restoring ? "resume" : watchStartIntent(locationRef.current, { popout });
      const startOver = intent === "start";
      if (intent === "ask") {
        // A bare address: ask before opening, so nobody waits for a disk just to be asked.
        const place = await preparePlayback(key).then((answer: any) => answer?.resume, () => null);
        if (cancelled) return;
        if (shouldResumeFromOffset(place?.offset_ms)) {
          setResumePlace(place);
          setNowMs(Number(place.offset_ms));
          setResumeOpen(true);
          setStatus("paused");
          return;
        }
      }
      try {
        const featuresData = await getFeatures().catch(() => null);
        if (!cancelled && typeof featuresData?.features?.llm_configured === "boolean") {
          setLlmConfigured(featuresData.features.llm_configured);
        }
        // The viewer left while the server was answering: opening now would play a title nobody asked for.
        if (cancelled) return;
        const payload = await chooseWebPlayback({
          features: featuresData,
          openEngine: async () =>
            openEnginePlayback(key, {
              profile: await detectBrowserPlaybackProfile(),
              startOver,
            }),
          startPlex: async () =>
            startLibraryPlayback(key, {
              startOver,
              rec: recRef.current,
              profile: await detectBrowserPlaybackProfile(),
            }),
          openNative: async () => {
            const profile = await detectBrowserPlaybackProfile();
            if (cancelled) return null;
            return (await openSession(key, { startOver, rec: recRef.current, profile }, nativePlaybackTransport)).session;
          },
        });
        if (!payload) return;
        if (cancelled) {
          try {
            await stopLibraryPlayback(payload.session_id, {});
          } catch {
            // ignore
          }
          return;
        }
        sessionRef.current = payload;
        seekTimelineOriginRef.current = Number(payload.start_offset_ms) || 0;
        seekCommittedMsRef.current = null;
        setSeekEpoch(0);
        setDurationMs(Number(payload.duration_ms) || 0);
        const continueAt = continueAtMsRef.current;
        {
          // Said once: a reload goes on from here, and does not start over again.
          const { pathname, search, state } = locationRef.current;
          if (watchStartIntent({ search }) !== "ask") {
            const rec = recRef.current;
            navigateRef.current(pathname, {
              replace: true,
              state: { ...(state || {}), ...(rec ? { rec } : {}), play: "resume" },
            });
          }
        }
        if (continueAt != null && Number.isFinite(Number(continueAt))) {
          const target = Math.max(0, Math.floor(Number(continueAt) || 0));
          let active = payload;
          const plexOffset = Number(payload.view_offset_ms) || 0;
          if (!payload.engine && payload.session_id && Math.abs(plexOffset - target) > 1500) {
            try {
              active = await seekLibraryPlayback(payload.session_id, target);
            } catch {
              // Play already started a session; keep that position if the seek fails.
            }
          } else if (
            payload.engine &&
            payload.session_id &&
            payload.plan !== "direct" &&
            Math.abs((Number(payload.start_offset_ms) || 0) - target) > 15_000
          ) {
            try {
              const raw = await setEnginePlaybackQuality(payload.session_id, {
                quality: String(payload.quality?.current || "original"),
                offsetMs: target,
              });
              const normalized = reshapeSession(raw);
              active = {
                ...payload,
                ...(normalized || raw),
                engine: true,
                view_offset_ms: target,
                start_offset_ms: Number(raw?.start_offset_ms ?? target),
                stream_url:
                  raw?.playlist_url || raw?.master_url || normalized?.stream_url || payload.stream_url,
              };
            } catch {
              // Keep the initial engine session if direct offset jump fails.
            }
          }
          if (cancelled) {
            try {
              await stopLibraryPlayback(active?.session_id || payload.session_id, {});
            } catch {
              // ignore
            }
            return;
          }
          seekTimelineOriginRef.current = Number(active?.start_offset_ms) || 0;
          sessionRef.current = active;
          setSession(active);
          setDurationMs(Number(active?.duration_ms) || Number(payload.duration_ms) || 0);
          setNowMs(Number(active?.start_offset_ms) || target);
          setResumeOpen(false);
          setPreroll(null);
          setStatus("ready");
        } else {
          const asksResume =
            intent === "ask" && shouldResumeFromOffset(payload.view_offset_ms) && payload.can_resume;
          const wantsPreroll = asksResume
            ? (notePrerollAsk(payload, { resumed: true }), false)
            : notePrerollAsk(payload, { startOver });
          setPrerollAsking(wantsPreroll);
          setSession(payload);
          setNowMs(Number(payload.start_offset_ms) || Number(payload.view_offset_ms) || 0);
          if (asksResume) {
            setResumeOpen(true);
            setStatus("paused");
          } else {
            if (wantsPreroll) await askForPreroll(() => cancelled);
            setStatus("ready");
          }
        }
      } catch (err) {
        if (!cancelled) {
          const message = (err as any)?.message || "This title couldn’t start in Projectionist.";
          setError(message);
          setStatus("error");
          if (autoplayNextRef.current) {
            setEndNote(message);
            setEnded(true);
          }
        }
      }
    })();
    return () => {
      cancelled = true;
      stopSession();
    };
  }, [askForPreroll, key, notePrerollAsk, popout, stopSession]);

  useEffect(() => {
    function refreshPref() {
      pauseWhenBackgroundedRef.current = loadPauseWhenBackgrounded();
      setBlackFrame(loadPlayBlackFrame());
    }
    refreshPref();
    window.addEventListener("storage", refreshPref);
    window.addEventListener(UI_PREFS_CHANGED_EVENT, refreshPref);
    return () => {
      window.removeEventListener("storage", refreshPref);
      window.removeEventListener(UI_PREFS_CHANGED_EVENT, refreshPref);
    };
  }, []);

  useEffect(() => {
    async function resumeAfterVisible() {
      const video = videoRef.current;
      // It ended while you were away: play() would start it again from an earlier place.
      if (finishedAtRef.current != null || video?.ended) return;
      const streamUrl = sessionRef.current?.stream_url || session?.stream_url || "";
      if (!canResumeAttachedStream({ video, streamUrl })) {
        await begin({ startOver: false });
        return;
      }
      try {
        const resumeAt = Number.isFinite(video.currentTime) && video.currentTime > 0 ? video.currentTime : undefined;
        hlsRef.current?.startLoad?.(resumeAt);
        await video.play();
        setStatus("playing");
      } catch {
        setStatus("paused");
      }
    }

    function onVisibility() {
      const state = document.visibilityState;
      const pausePref = pauseWhenBackgroundedRef.current;
      const video = videoRef.current;
      const playing = Boolean(video && !video.paused && !video.ended);

      if (state === "hidden") {
        const remembered = notePlayingBeforeHide({ playing, visibilityState: state });
        if (remembered != null) wasPlayingBeforeHideRef.current = remembered;
        // Default: keep buffering/playing through Mac Spaces / tab hide.
        // Opt-in: soft-pause without killing the Plex session.
        if (
          shouldPauseOnVisibilityHide({ pauseWhenBackgrounded: pausePref, visibilityState: state })
        ) {
          if (video && !video.paused) {
            video.pause();
            hlsRef.current?.stopLoad?.();
            setStatus("paused");
            sendProgress("paused", video);
          }
        }
        return;
      }

      if (
        shouldAutoResumePlayback({
          wasPlaying: wasPlayingBeforeHideRef.current,
          visibilityState: state,
        })
      ) {
        // Recover when opt-in paused us, or when the browser forced a pause.
        if (pausePref || (video && video.paused)) {
          wasPlayingBeforeHideRef.current = false;
          resumeAfterVisible();
        } else {
          wasPlayingBeforeHideRef.current = false;
        }
      }
    }

    function onPageHide(event: any) {
      // Flush shrunk playhead whenever we leave the foreground.
      if (floatedRef.current) {
        const video = videoRef.current;
        const current = sessionRef.current;
        const holding = isHoldingResume(current?.session_id) || resumeOpenRef.current;
        onPlayheadRef.current?.({
          offsetMs: holding
            ? resumeHoldRef.current?.targetMs ?? (Number(current?.view_offset_ms) || 0)
            : Math.round((video?.currentTime || 0) * 1000),
          title: displayTitle(current),
          flush: true,
        });
      }
      // iPad Safari fires pagehide on lock / app switch with persisted=true (bfcache).
      // Keep the session so pageshow can resume open→resume→done.
      if (!shouldStopSessionOnPageHide({ persisted: Boolean(event?.persisted) })) {
        return;
      }
      // Real navigation / close — free the transcoder.
      stopSession();
    }

    function onPageShow(event: any) {
      if (
        !shouldResumeOnPageShow({
          persisted: Boolean(event?.persisted),
          wasPlaying: wasPlayingBeforeHideRef.current,
        })
      ) {
        return;
      }
      wasPlayingBeforeHideRef.current = false;
      resumeAfterVisible();
    }

    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("pageshow", onPageShow);
    };
    // begin / sendProgress / session are stable enough via refs for this lifecycle.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- visibility controller
  }, [stopSession]);

  useEffect(() => {
    function onWindowKey(event: any) {
      if (stillWatchingOpenRef.current) return;
      // Focused player (and its scrubber) already receive keydown on the stage.
      const root = document.querySelector("[data-testid='library-player']");
      if (root?.contains(event.target)) return;
      if (!isPlayShortcutBlockedTarget(event.target) && !isEditableShortcutTarget(event.target)) {
        if (isStillWatchingContinueKey(event)) playKeyRef.current.resetAutoplayStreak?.();
      }
      if (playKeyRef.current.handleSubtitleTimingKey?.(event)) return;
      dispatchLibraryPlayKey(event, playKeyRef.current);
    }
    window.addEventListener("keydown", onWindowKey);
    return () => window.removeEventListener("keydown", onWindowKey);
  }, []);

  useEffect(() => {
    const sessionApi = navigator.mediaSession;
    if (!sessionApi) return undefined;
    let lastPositionAt = 0;
    function controls() {
      return {
        onPlay: () => {
          if (videoRef.current?.paused) playKeyRef.current.togglePlayback?.();
        },
        onPause: () => {
          if (videoRef.current && !videoRef.current.paused) playKeyRef.current.togglePlayback?.();
        },
        onSeek: (seconds: number) => {
          if (videoRef.current && Number.isFinite(seconds)) videoRef.current.currentTime = seconds;
        },
        onSkip: (delta: number) => playKeyRef.current.skipBy?.(delta),
      };
    }
    function publish(forcePosition = false) {
      const current = sessionRef.current;
      if (!current) {
        clearPlaybackMediaSession(sessionApi as never);
        return;
      }
      const now = Date.now();
      if (!forcePosition && now - lastPositionAt < 1000) return;
      lastPositionAt = now;
      const video = videoRef.current;
      const knownDurationSec = Number(current.duration_ms) > 0 ? Number(current.duration_ms) / 1000 : 0;
      const mediaDurationSec = Number.isFinite(video?.duration) ? Number(video.duration) : 0;
      const displayPosSec =
        playheadMsFromMedia({
          currentTimeSec: video?.currentTime || 0,
          originMs: seekTimelineOriginRef.current,
        }) / 1000;
      syncPlaybackMediaSession(
        sessionApi as never,
        {
          title: displayTitle(current),
          artwork: String(current.poster_url || ""),
          paused: Boolean(video?.paused ?? true),
          duration: knownDurationSec || mediaDurationSec || 0,
          position: displayPosSec,
          ...controls(),
        },
        window.location.origin,
      );
    }
    publish(true);
    const video = videoRef.current;
    const onChange = () => publish(true);
    const onTime = () => publish(false);
    video?.addEventListener("play", onChange);
    video?.addEventListener("pause", onChange);
    video?.addEventListener("timeupdate", onTime);
    return () => {
      video?.removeEventListener("play", onChange);
      video?.removeEventListener("pause", onChange);
      video?.removeEventListener("timeupdate", onTime);
      clearPlaybackMediaSession(sessionApi as never);
    };
  }, [session]);

  async function sendProgress(state: any, video: any) {
    const current = sessionRef.current;
    if (!current?.session_id) return;
    if (isHoldingResume(current.session_id) || resumeOpenRef.current) return;
    if (finishedAtRef.current != null && state !== "stopped") return;
    const now = Date.now();
    if (
      state !== "stopped" &&
      state !== "paused" &&
      !shouldSendProgress(lastProgressAtRef.current, now)
    )
      return;
    lastProgressAtRef.current = now;
    const timeMs =
      finishedAtRef.current ??
      playheadMsFromMedia({
        currentTimeSec: video?.currentTime || 0,
        originMs: seekTimelineOriginRef.current,
      });
    const reportedDuration =
      durationMs > 0
        ? durationMs
        : Math.round((Number.isFinite(video?.duration) ? video.duration : 0) * 1000);
    try {
      const report = current.engine ? progressEnginePlayback : progressLibraryPlayback;
      await report(current.session_id, {
        state,
        time_ms: timeMs,
        duration_ms: reportedDuration,
      });
      rememberPlayedProgress(current, timeMs, reportedDuration);
    } catch {
      // Progress is best-effort.
    }
  }

  function applyLocalSkip(deltaSeconds: any) {
    releaseResumeHold();
    const video = videoRef.current;
    if (!video) return;
    const originSec = seekTimelineOriginRef.current / 1000;
    const titleDuration = durationMs > 0 ? durationMs / 1000 : 0;
    const mediaDuration = Number.isFinite(video.duration) ? video.duration : 0;
    const fullDuration = titleDuration || mediaDuration || 0;
    const targetDisplay = clampTime(originSec + (video.currentTime || 0) + deltaSeconds, fullDuration);
    if (
      sessionRef.current?.engine &&
      engineSeekNeedsRestart({
        targetSec: targetDisplay,
        originSec,
        mediaDurationSec: mediaDuration,
        titleDurationSec: fullDuration,
        plan: sessionRef.current?.plan,
      })
    ) {
      const label = deltaSeconds < 0 ? `−${Math.abs(deltaSeconds)}s` : `+${deltaSeconds}s`;
      setSkipChip(label);
      window.setTimeout(() => setSkipChip(""), 900);
      seekToOffsetMs(Math.round(targetDisplay * 1000));
      return;
    }
    const next = clampTime(
      (video.currentTime || 0) + deltaSeconds,
      mediaDuration || fullDuration,
    );
    try {
      video.currentTime = next;
    } catch {
      // Some browsers reject currentTime before metadata.
    }
    setNowMs(
      playheadMsFromMedia({
        currentTimeSec: next,
        originMs: seekTimelineOriginRef.current,
      }),
    );
    const label = deltaSeconds < 0 ? `−${Math.abs(deltaSeconds)}s` : `+${deltaSeconds}s`;
    setSkipChip(label);
    window.setTimeout(() => setSkipChip(""), 900);
  }

  function displayedPlayheadMs() {
    const video = videoRef.current;
    return playheadMsFromMedia({
      currentTimeSec: video?.currentTime || 0,
      originMs: seekTimelineOriginRef.current,
    });
  }

  function clearSeekPaintTimer() {
    if (seekPaintTimerRef.current) {
      window.clearTimeout(seekPaintTimerRef.current);
      seekPaintTimerRef.current = null;
    }
  }

  function armSeekPaintTimer() {
    clearSeekPaintTimer();
    seekPaintTimerRef.current = window.setTimeout(() => {
      seekPaintTimerRef.current = null;
      // The film may still be loading under a pre-roll or the curator. Count from its end.
      if (filmHeldRef.current) {
        armSeekPaintTimer();
        return;
      }
      void failSeekRef.current(SEEK_FAILED_MESSAGE);
    }, SEEK_PICTURE_TIMEOUT_MS);
  }

  function holdSeekPicture() {
    const video = videoRef.current;
    if (!pictureHoldRef.current) {
      savedMutedRef.current = Boolean(video?.muted);
      wasPlayingRef.current = video ? !video.paused || !startedPlayingRef.current : true;
      setHoldFrame(capturePlaybackHoldFrame(video));
    }
    pictureHoldRef.current = true;
    setPictureHold(true);
    if (video) {
      try {
        video.pause();
      } catch {
        // Ignore pause races while the element is being swapped.
      }
      video.muted = true;
    }
  }

  function releaseSeekPicture() {
    const video = videoRef.current;
    pictureHoldRef.current = false;
    setPictureHold(false);
    setHoldFrame("");
    clearSeekPaintTimer();
    if (video) video.muted = savedMutedRef.current;
  }

  function handlePictureReady() {
    if (!pictureHoldRef.current) return;
    try {
      latencyTrackerRef.current?.pictureReady();
    } catch {
      // never disturb playback
    }
    const video = videoRef.current;
    // A native stream says where it begins. A Plex one may count from there or from the film's start.
    seekTimelineOriginRef.current = sessionRef.current?.native
      ? Number(sessionRef.current.start_offset_ms) || 0
      : seekTimelineOriginMs({
          currentTimeSec: video?.currentTime,
          committedOffsetMs: seekCommittedMsRef.current,
        });
    const failed = seekFailedRef.current;
    releaseSeekPicture();
    setSeeking(false);
    if (!failed) setError("");
    if (!video) return;
    // Something is on top: the film starts by itself when that ends.
    if (filmHeldRef.current) return;
    if (wasPlayingRef.current) {
      if (video.paused) video.play?.().catch(() => {});
    } else {
      video.pause();
    }
  }

  async function failSeek(message: any) {
    latencyTrackerRef.current?.restartCancel();
    if (seekFailingRef.current) return;
    seekFailingRef.current = true;
    const text = message || SEEK_FAILED_MESSAGE;
    setError(text);
    seekFailedRef.current = true;
    clearSeekPaintTimer();
    const current = sessionRef.current;
    const restore = seekRestoreMsRef.current;
    if (
      !seekRestoreAttemptedRef.current &&
      current?.session_id &&
      !current?.engine &&
      restore != null
    ) {
      seekRestoreAttemptedRef.current = true;
      try {
        const next = await seekLibraryPlayback(current.session_id, restore);
        const merged = { ...current, ...next };
        sessionRef.current = merged;
        setSession(merged);
        setNowMs(restore);
        seekCommittedMsRef.current = restore;
        seekReloadArmedRef.current = true;
        holdSeekPicture();
        setSeekEpoch((epoch) => epoch + 1);
        armSeekPaintTimer();
        seekFailingRef.current = false;
        return;
      } catch {
        // The previous position could not be reopened either.
      }
    }
    seekReloadArmedRef.current = false;
    releaseSeekPicture();
    setSeeking(false);
    setStatus("paused");
    seekFailingRef.current = false;
  }

  failSeekRef.current = failSeek;

  nativeHlsErrorRef.current = (data: any) => {
    const current = sessionRef.current;
    if (!current?.native || !current.session_id) return false;
    const details = String(data?.details || "");
    if (details === "levelLoadError" && Number(data.response?.code) === 404) return followNewStream();
    // A ready copy has every segment from the start, and its playlist is never asked for
    // again: a missing one means the file has gone, and only the player can notice.
    const gone = current.backend === "copy" && details === "fragLoadError" && Number(data.response?.code) === 404;
    if (!data?.fatal && !gone) return false;
    // Fetch errors are the player's to retry (TheaterPlayer restarts loading) and the
    // server's watchdog fails over a dead backend. Media this browser can't decode,
    // or a playlist or segment it can't parse, won't get better on retry: the
    // session moves to its next step at the playhead and the player reloads.
    const unplayable = String(data.type || "") === "mediaError" || /Parsing/i.test(details);
    if (!unplayable && !gone) return false;
    if (nativeFailingRef.current) return true;
    nativeFailingRef.current = true;
    const at = Math.max(0, Math.round(displayedPlayheadMs()));
    if (gone && Date.now() - copyGoneAtRef.current > 15_000) {
      // Start again here: from the copy if it is back or was moved, else from the original.
      copyGoneAtRef.current = Date.now();
      beginSeekPictureHold();
      void applySeekRestartNow(at, { exact: true }).finally(() => {
        nativeFailingRef.current = false;
      });
      return true;
    }
    const reason = details || String(data.type || "media_error");
    beginSeekPictureHold();
    void applySeekRestartNow(at, {
      request: (sessionId: string, positionMs: number) => failNativePlayback(sessionId, positionMs, reason),
    }).finally(() => {
      nativeFailingRef.current = false;
    });
    return true;
  };


  /**
   * The server refused our playlist: the film goes on in a new stream (Plex took over, or
   * the server restarted). Load that one at the playhead.
   */
  function followNewStream(): boolean {
    const current = sessionRef.current;
    // A skip or a quality change replaces the playlist too, and loads the new one itself.
    if (pictureHoldRef.current || seekRestartPendingMsRef.current != null) return false;
    if (nativeFailingRef.current) return true;
    nativeFailingRef.current = true;
    const sessionId = String(current.session_id);
    const replaced = () => String(sessionRef.current?.session_id || "") !== sessionId || pictureHoldRef.current;
    void readEnginePlayback(sessionId)
      .then(async (fresh) => {
        if (replaced()) return;
        if (!fresh?.playable) throw new Error("no stream to follow");
        const at = Math.max(
          0,
          Math.round(
            Number(videoRef.current?.videoWidth) > 0
              ? displayedPlayheadMs()
              : Number(current.view_offset_ms) || Number(current.start_offset_ms) || 0,
          ),
        );
        beginSeekPictureHold();
        // Skipped back just before the switch: the new stream begins after this place.
        const before = at < (Number(fresh.start_offset_ms) || 0);
        await applySeekRestartNow(at, { exact: true, ...(before ? {} : { request: async () => fresh }) });
      })
      .catch(() => {
        // The server didn't answer, or has nothing to play yet: ask for the playlist again.
        window.setTimeout(() => {
          if (!replaced()) hlsRef.current?.startLoad?.(videoRef.current?.currentTime || -1);
        }, 1000);
      })
      .finally(() => {
        nativeFailingRef.current = false;
      });
    return true;
  }

  async function applySeekRestartNow(
    offsetMs: any,
    {
      request = seekLibraryPlayback,
      exact = false,
    }: { request?: (sessionId: string, offsetMs: number) => Promise<any>; exact?: boolean } = {},
  ) {
    const current = sessionRef.current;
    if (!current?.session_id) {
      latencyTrackerRef.current?.restartCancel();
      releaseSeekPicture();
      setSeeking(false);
      return;
    }
    // An earlier stream's wait for a picture must not run out on this one.
    clearSeekPaintTimer();
    seekCommittedMsRef.current = offsetMs;
    setSeeking(true);
    try {
      let next = await request(current.session_id, offsetMs);
      if (next?.native) {
        next = { ...current, ...(reshapeSession(next) || next) };
        next.view_offset_ms = newStreamOffsetMs({
          startOffsetMs: next.start_offset_ms,
          targetMs: offsetMs,
          exact,
          backend: next.backend,
        });
        seekCommittedMsRef.current = Number(next.start_offset_ms ?? offsetMs) || 0;
      }
      sessionRef.current = next;
      setSession(next);
      setNowMs(offsetMs);
      rememberPlayedProgress(next, offsetMs, Number(next.duration_ms) || durationMs);
      seekReloadArmedRef.current = true;
      setSeekEpoch((epoch) => epoch + 1);
      armSeekPaintTimer();
    } catch (err) {
      await failSeek((err as any)?.message || SEEK_FAILED_MESSAGE);
    }
  }

  /** Hold the current picture (and remember where to restore) while a restart reloads. */
  function beginSeekPictureHold() {
    if (pictureHoldRef.current) return;
    const playingMs = displayedPlayheadMs();
    seekRestoreMsRef.current = playingMs > 0 ? playingMs : Math.max(0, Math.round(nowMs));
    seekRestoreAttemptedRef.current = false;
    seekFailedRef.current = false;
    seekReloadArmedRef.current = false;
    holdSeekPicture();
  }

  /** Debounce Plex session-restart seeks from scrub / skip spam. */
  function applySeekRestart(offsetMs: any, { track = true } = {}) {
    if (track) {
      try {
        latencyTrackerRef.current?.restartBegin();
      } catch {
        // never disturb playback
      }
    }
    beginSeekPictureHold();
    seekRestartPendingMsRef.current = offsetMs;
    setSeeking(true);
    if (seekRestartTimerRef.current) {
      window.clearTimeout(seekRestartTimerRef.current);
    }
    seekRestartTimerRef.current = window.setTimeout(() => {
      seekRestartTimerRef.current = null;
      const pending = seekRestartPendingMsRef.current;
      seekRestartPendingMsRef.current = null;
      if (pending == null) return;
      void applySeekRestartNow(pending);
    }, SEEK_RESTART_DEBOUNCE_MS);
  }

  const handleHlsError = useCallback(
    (data: any) => {
      // A slow network shows up as fragment timeouts before the buffer stalls.
      if (
        data?.details === "bufferStalledError" ||
        data?.details === "fragLoadTimeOut" ||
        data?.details === "fragLoadError"
      ) {
        recordAutoStallRef.current();
      }
      if (data?.fatal) noteLogError(String(data?.details || data?.type || "hls"), { fatal: true });
      if (handleEngineHlsError(data)) return true;
      const current = sessionRef.current;
      if (!data?.fatal || !current?.session_id || current.engine) return false;
      if (data.type !== "networkError") return false;
      const now = Date.now();
      if (now - plexRecoverRef.current < 15_000) return false;
      plexRecoverRef.current = now;
      applySeekRestart(Math.max(0, Math.round(displayedPlayheadMs())), { track: false });
      return true;
    },
    [handleEngineHlsError, noteLogError],
  );

  /** Switching to/from Plex burn-in restarts the transcode at the playhead. */
  async function restartPlaybackCaptions(subtitleStreamId: any, offsetMs: any) {
    const current = sessionRef.current;
    if (!current?.session_id) return;
    const target = Math.max(0, Math.floor(Number(offsetMs) || 0));
    if (!pictureHoldRef.current) {
      seekRestoreMsRef.current = target;
      seekRestoreAttemptedRef.current = false;
      seekFailedRef.current = false;
      seekReloadArmedRef.current = false;
      holdSeekPicture();
    }
    seekCommittedMsRef.current = target;
    setSeeking(true);
    try {
      const next = await setLibraryPlaybackSubtitles(current.session_id, {
        subtitleStreamId,
        offsetMs: target,
      });
      sessionRef.current = next;
      setSession(next);
      setNowMs(target);
      seekReloadArmedRef.current = true;
      setSeekEpoch((epoch) => epoch + 1);
      armSeekPaintTimer();
    } catch (err) {
      await failSeek((err as any)?.message || SEEK_FAILED_MESSAGE);
    }
  }

  const qualityMetadata = session
    ? normalizeQualityMetadata(session.quality, session.engine ? session.plan || "remux" : "remux")
    : null;

  /** Switch Plex or Engine quality at the current playhead, keeping subtitles and position intact. */
  async function switchPlaybackQuality(
    qualityId: string,
    { fromAuto = false, offsetOverrideMs = null }: { fromAuto?: boolean; offsetOverrideMs?: number | null } = {},
  ): Promise<boolean> {
    const current = sessionRef.current;
    if (!current?.session_id || qualitySwitchingRef.current) return false;
    const target = Math.max(
      0,
      Math.floor(
        offsetOverrideMs != null ? Number(offsetOverrideMs) || 0 : displayedPlayheadMs(),
      ),
    );
    qualitySwitchingRef.current = true;
    setQualitySwitching(true);
    setQualityError("");
    try {
      let next: any;
      if (current.engine) {
        const raw = await setEnginePlaybackQuality(current.session_id, {
          quality: qualityId,
          offsetMs: target,
        });
        next = reshapeSession(raw) || {
          ...current,
          ...raw,
          engine: true,
          stream_url: raw?.playlist_url || raw?.master_url || current.stream_url,
        };
        next = {
          ...current,
          ...next,
          engine: true,
          view_offset_ms: newStreamOffsetMs({
            startOffsetMs: raw?.start_offset_ms ?? target,
            targetMs: target,
            backend: raw?.backend,
          }),
          start_offset_ms: Number(raw?.start_offset_ms ?? target),
          stream_url: raw?.playlist_url || raw?.master_url || next.stream_url,
        };
      } else {
        const raw = await setLibraryPlaybackQuality(current.session_id, {
          quality: qualityId,
          offsetMs: target,
        });
        next = { ...current, ...raw };
      }

      const actualOrigin = Number(next?.start_offset_ms ?? target);
      const playsFrom = (current.engine && Number(next.view_offset_ms)) || actualOrigin;
      if (!pictureHoldRef.current) {
        seekRestoreMsRef.current = playsFrom;
        seekRestoreAttemptedRef.current = false;
        seekFailedRef.current = false;
        seekReloadArmedRef.current = false;
        holdSeekPicture();
      }
      seekCommittedMsRef.current = actualOrigin;
      seekTimelineOriginRef.current = actualOrigin;
      setSeeking(true);
      sessionRef.current = next;
      setSession(next);
      setNowMs(playsFrom);
      seekReloadArmedRef.current = true;
      setSeekEpoch((epoch) => epoch + 1);
      armSeekPaintTimer();
      stallTrackerRef.current.reset();
      try {
        playLogRef.current?.mark("quality", null, { to: String(qualityId), auto: Boolean(fromAuto) });
      } catch {
        // never disturb playback
      }

      if (fromAuto) {
        const nextMeta = normalizeQualityMetadata(next.quality, next.plan || "transcode");
        const step =
          nextMeta.available.find((s) => s.id === qualityId) || {
            id: qualityId,
            label: qualityId,
            short_label: qualityId,
          };
        toast({
          id: "watch-quality-stepdown",
          text: formatQualityStepDownToast(step),
          tone: "info",
          testId: "pl-quality-toast",
        });
      }
      return true;
    } catch (err) {
      if (fromAuto) {
        autoSteppedDownRef.current = 0;
      }
      setQualityError(
        (err as any)?.message || "Could not change quality. Keeping current quality.",
      );
      return false;
    } finally {
      qualitySwitchingRef.current = false;
      setQualitySwitching(false);
    }
  }

  /** Manual quality selection lasts for this playback session only (does not overwrite Auto pref). */
  function selectQualityOption(qualityId: string) {
    const current = sessionRef.current;
    if (!current?.session_id || qualitySwitchingRef.current) return;
    setAutoQuality(false);
    autoSteppedDownRef.current = 0;
    stallTrackerRef.current.reset();
    const currentQuality = String(current.quality?.current || "original").toLowerCase();
    if (currentQuality === qualityId) {
      setQualityError("");
      return;
    }
    void switchPlaybackQuality(qualityId, { fromAuto: false });
  }

  /** Selecting Auto persists across sessions and resets stall step-down state. */
  function selectAutoQuality() {
    if (qualitySwitchingRef.current) return;
    accountAutoQualityRef.current = true;
    void patchAuthMe({ playback: { default_quality: "auto" } }).catch(() => {});
    setAutoQuality(true);
    autoSteppedDownRef.current = 0;
    stallTrackerRef.current.reset();
    setQualityError("");
    const current = sessionRef.current;
    const currentQuality = String(current?.quality?.current || "original").toLowerCase();
    if (current?.session_id && currentQuality !== "original") {
      void switchPlaybackQuality("original", { fromAuto: false });
    }
  }

  recordAutoStallRef.current = () => {
    if (
      !autoQualityRef.current ||
      !autoStepAllowed(autoSteppedDownRef.current) ||
      qualitySwitchingRef.current
    ) {
      return;
    }
    const current = sessionRef.current;
    if (
      !current?.session_id ||
      !current.stream_url ||
      pictureHoldRef.current ||
      resumeOpenRef.current ||
      ended ||
      error ||
      preroll
    ) {
      return;
    }
    const triggered = stallTrackerRef.current.recordStall(Date.now());
    if (!triggered) return;
    const meta = normalizeQualityMetadata(
      current.quality,
      current.engine ? current.plan || "remux" : "remux",
    );
    const lower = nextLowerQualityStep(meta);
    if (!lower) return;
    autoSteppedDownRef.current = Date.now();
    stallTrackerRef.current.reset();
    void switchPlaybackQuality(lower.id, { fromAuto: true });
  };

  useEffect(() => {
    if (!videoEl || !autoQuality) return undefined;
    const onStallEvent = () => {
      recordAutoStallRef.current();
    };
    videoEl.addEventListener("waiting", onStallEvent);
    videoEl.addEventListener("stalled", onStallEvent);
    return () => {
      videoEl.removeEventListener("waiting", onStallEvent);
      videoEl.removeEventListener("stalled", onStallEvent);
    };
  }, [videoEl, autoQuality]);

  /** Switch audio track on Engine (hls.js without video restart) or Plex (fresh transcode at offset). */
  async function selectAudioTrack(track: AudioTrack, { persist = true }: { persist?: boolean } = {}) {
    const current = sessionRef.current;
    if (!current?.session_id || !track?.id) return;
    const currentTracks = normalizeAudioTracks(current.audio_tracks, current.selected_audio_stream_id);
    const currentSelected =
      String(current.selected_audio_stream_id || "").trim() ||
      currentTracks.find((item) => item.selected)?.id ||
      "";
    if (track.id === currentSelected && !audioPreparingId) {
      setAudioError("");
      return;
    }

    const seq = ++audioSwitchSeqRef.current;
    clearAudioPoll();
    setAudioError("");
    const ratingKey = subtitleKeyRef.current || String(current.rating_key || "").trim();

    if (current.native) {
      // The server starts a new stream for the track, as it does for a seek: hold the
      // picture and reload at the playhead.
      const playingMs = displayedPlayheadMs();
      const at = playingMs > 0 ? Math.round(playingMs) : Math.max(0, Math.round(nowMs));
      setAudioPreparingId(track.id);
      let next: any;
      try {
        next = await setEnginePlaybackAudio(current.session_id, { audioStreamId: track.id, offsetMs: at });
      } catch {
        if (seq !== audioSwitchSeqRef.current) return;
        setAudioPreparingId("");
        setAudioError("Couldn't switch audio track. Continuing with current audio.");
        return;
      }
      if (seq !== audioSwitchSeqRef.current || sessionRef.current?.session_id !== current.session_id) return;
      const chosen = { ...next, selected_audio_stream_id: String(next?.selected_audio_stream_id || track.id) };
      beginSeekPictureHold();
      await applySeekRestartNow(at, { request: async () => chosen, exact: true });
      setAudioPreparingId("");
      if (persist && ratingKey) {
        void putMyTitlePrefs(ratingKey, { audio_track: track.id }).catch(() => {});
      }
      return;
    }

    if (current.engine) {
      const commitReadyEngineTrack = (freshSession: any) => {
        const merged = {
          ...sessionRef.current,
          ...freshSession,
          engine: true,
          view_offset_ms: sessionRef.current?.view_offset_ms ?? freshSession?.view_offset_ms ?? 0,
          stream_url: sessionRef.current?.stream_url || freshSession?.master_url || "",
          selected_audio_stream_id: track.id,
        };
        const updatedTracks = normalizeAudioTracks(merged.audio_tracks, track.id);
        merged.audio_tracks = updatedTracks;
        sessionRef.current = merged;
        setSession(merged);
        applyHlsAudioTrack(track, updatedTracks);
        if (persist && ratingKey) {
          void putMyTitlePrefs(ratingKey, { audio_track: track.id }).catch(() => {});
        }
        setAudioPreparingId("");
      };

      setAudioPreparingId(track.id);
      try {
        const resp = await setEnginePlaybackAudio(current.session_id, { audioStreamId: track.id });
        if (seq !== audioSwitchSeqRef.current || sessionRef.current?.session_id !== current.session_id) {
          return;
        }
        const respTracks = normalizeAudioTracks(resp?.audio_tracks, track.id);
        const targetState = respTracks.find((item) => item.id === track.id);
        const statusNow = String(
          targetState?.status || (targetState?.ready === false ? "preparing" : "ready"),
        );
        if (statusNow === "error") {
          setAudioPreparingId("");
          setAudioError("Couldn't prepare that audio track. Continuing with current audio.");
          return;
        }
        if (statusNow === "ready") {
          commitReadyEngineTrack(resp);
          return;
        }
        setSession((prev: any) =>
          prev && prev.session_id === current.session_id
            ? {
                ...prev,
                audio_tracks: respTracks.map((item) => ({
                  ...item,
                  selected: item.id === currentSelected,
                })),
              }
            : prev,
        );
        const deadline = Date.now() + 60_000;
        const pollUntilReady = async () => {
          if (seq !== audioSwitchSeqRef.current || sessionRef.current?.session_id !== current.session_id) {
            return;
          }
          try {
            const fresh = await readEnginePlayback(current.session_id);
            if (seq !== audioSwitchSeqRef.current || sessionRef.current?.session_id !== current.session_id) {
              return;
            }
            const freshTracks = normalizeAudioTracks(fresh?.audio_tracks, track.id);
            const polled = freshTracks.find((item) => item.id === track.id);
            const polledStatus = String(polled?.status || (polled?.ready ? "ready" : "preparing"));
            if (polledStatus === "ready") {
              commitReadyEngineTrack(fresh);
              return;
            }
            if (polledStatus === "error" || Date.now() >= deadline) {
              setAudioPreparingId("");
              setAudioError("Couldn't prepare that audio track. Continuing with current audio.");
              return;
            }
          } catch (pollErr) {
            if (seq !== audioSwitchSeqRef.current) return;
            setAudioPreparingId("");
            setAudioError(
              (pollErr as any)?.message || "Couldn't switch audio track. Continuing with current audio.",
            );
            return;
          }
          audioPollTimerRef.current = window.setTimeout(() => {
            void pollUntilReady();
          }, 350);
        };
        audioPollTimerRef.current = window.setTimeout(() => {
          void pollUntilReady();
        }, 350);
      } catch (err) {
        if (seq !== audioSwitchSeqRef.current) return;
        setAudioPreparingId("");
        setAudioError((err as any)?.message || "Couldn't switch audio track. Continuing with current audio.");
      }
      return;
    }

    // Plex path: call audio-switch endpoint with current playhead offset.
    // Do not interrupt video playback if Plex rejects the switch, and ignore
    // overlapping clicks while a switch is already in flight.
    if (audioPreparingId) return;
    const playingMs = displayedPlayheadMs();
    const targetMs = playingMs > 0 ? Math.round(playingMs) : Math.max(0, Math.round(nowMs));
    setAudioPreparingId(track.id);
    try {
      const next = await setLibraryPlaybackAudio(current.session_id, {
        audioStreamId: track.id,
        offsetMs: targetMs,
      });
      if (seq !== audioSwitchSeqRef.current || sessionRef.current?.session_id !== current.session_id) {
        return;
      }
      const nextSession = {
        ...current,
        ...next,
        selected_audio_stream_id: String(next?.selected_audio_stream_id || track.id),
      };
      sessionRef.current = nextSession;
      setSession(nextSession);
      // Hold the frame so handlePictureReady computes seekTimelineOriginMs once
      // the restarted copyts=1 playlist paints (never double-adding targetMs).
      seekRestoreMsRef.current = targetMs;
      seekRestoreAttemptedRef.current = false;
      seekFailedRef.current = false;
      seekCommittedMsRef.current = targetMs;
      setNowMs(targetMs);
      holdSeekPicture();
      seekReloadArmedRef.current = true;
      setSeekEpoch((epoch) => epoch + 1);
      armSeekPaintTimer();
      if (persist && ratingKey) {
        void putMyTitlePrefs(ratingKey, { audio_track: track.id }).catch(() => {});
      }
      setAudioPreparingId("");
    } catch (err) {
      if (seq !== audioSwitchSeqRef.current) return;
      setAudioPreparingId("");
      setAudioError((err as any)?.message || "Couldn't switch audio track. Continuing with current audio.");
    }
  }

  // Remembered audio track per member per title: restore once when the session opens.
  useEffect(() => {
    const sid = String(session?.session_id || "").trim();
    const rk = String(session?.rating_key || "").trim();
    // "ready" can pass too quickly to be seen here, so the states after it count as well.
    if (!sid || !rk || !["ready", "loading", "playing"].includes(status)) return;
    const restoreKey = `${sid}:${profileId}`;
    if (audioRestoredRef.current === restoreKey) return;
    const tracks = normalizeAudioTracks(session?.audio_tracks, session?.selected_audio_stream_id);
    if (tracks.length < 2) {
      audioRestoredRef.current = restoreKey;
      return;
    }
    audioRestoredRef.current = restoreKey;
    const applySaved = (savedId: string) => {
      if (!savedId) return;
      const currentSelected =
        String(session?.selected_audio_stream_id || "").trim() ||
        tracks.find((item) => item.selected)?.id ||
        "";
      if (savedId === currentSelected) return;
      const match = tracks.find((item) => item.id === savedId);
      if (match) {
        void selectAudioTrack(match, { persist: false });
      }
    };
    getMyTitlePrefs(rk)
      .then((prefs) => {
        const fromAccount = String(prefs?.audio_track || "").trim();
        applySaved(fromAccount);
      })
      .catch(() => {});
  }, [session?.session_id, session?.rating_key, profileId, status]);

  /** Local currentTime when the engine playlist can seek, or when the point is buffered. */
  function seekToOffsetMs(offsetMs: any) {
    const video = videoRef.current;
    const mediaDuration = Number.isFinite(video?.duration) ? Number(video?.duration) : 0;
    const durationS = (durationMs > 0 ? durationMs / 1000 : 0) || mediaDuration || 0;
    const target = clampTime(offsetMs / 1000, durationS);
    const targetMs = Math.round(target * 1000);
    if (sessionRef.current?.engine && video) {
      releaseResumeHold();
      const originSec = seekTimelineOriginRef.current / 1000;
      if (
        engineSeekNeedsRestart({
          targetSec: target,
          originSec,
          mediaDurationSec: mediaDuration,
          titleDurationSec: durationS,
          plan: sessionRef.current?.plan,
        })
      ) {
        const currentQuality = String(sessionRef.current?.quality?.current || "original");
        void switchPlaybackQuality(currentQuality, { fromAuto: false, offsetOverrideMs: targetMs });
        return;
      }
      const mediaTarget = Math.max(0, target - originSec);
      try {
        video.currentTime = mediaTarget;
      } catch {
        // Metadata may not be ready yet. The VOD playlist still seeks once it is.
      }
      setNowMs(
        playheadMsFromMedia({
          currentTimeSec: mediaTarget,
          originMs: seekTimelineOriginRef.current,
        }),
      );
      return;
    }
    if (video && canLocalSeekTo(video, target) && !seekReloadArmedRef.current) {
      if (seekRestartTimerRef.current) {
        window.clearTimeout(seekRestartTimerRef.current);
        seekRestartTimerRef.current = null;
        seekRestartPendingMsRef.current = null;
      }
      if (pictureHoldRef.current) {
        releaseSeekPicture();
        setSeeking(false);
      }
      try {
        video.currentTime = target;
      } catch {
        // Some browsers reject currentTime before metadata.
      }
      setNowMs(
        playheadMsFromMedia({
          currentTimeSec: target,
          originMs: seekTimelineOriginRef.current,
        }),
      );
      return;
    }
    applySeekRestart(targetMs);
  }

  function skipBy(deltaSeconds: any, { preferLocal = true } = {}) {
    resetAutoplayStreak();
    const video = videoRef.current;
    const titleDuration = durationMs > 0 ? durationMs / 1000 : 0;
    const duration = titleDuration || video?.duration || 0;
    const originSec = seekTimelineOriginRef.current / 1000;
    const mediaNow = video?.currentTime || 0;
    const displayNow = mediaNow + originSec || nowMs / 1000;
    const targetDisplay = clampTime(displayNow + deltaSeconds, duration);
    const targetMedia = Math.max(0, targetDisplay - originSec);
    const inBuffer = canLocalSeekTo(video, targetMedia);
    if (preferLocal && video && (Math.abs(deltaSeconds) <= WATCH_SKIP_SECONDS || inBuffer)) {
      applyLocalSkip(deltaSeconds);
      return;
    }
    if (sessionRef.current?.engine) {
      seekToOffsetMs(Math.round(targetDisplay * 1000));
    } else {
      applySeekRestart(Math.round(targetDisplay * 1000));
    }
    const label = deltaSeconds < 0 ? `−${Math.abs(deltaSeconds)}s` : `+${deltaSeconds}s`;
    setSkipChip(label);
    window.setTimeout(() => setSkipChip(""), 900);
  }

  function scrubDurationMs() {
    return durationMs || Math.round((videoRef.current?.duration || 0) * 1000);
  }

  function previewScrub(pct: any) {
    const duration = scrubDurationMs();
    setScrubPct(pct);
    if (duration) setNowMs(msFromScrubPct(pct, duration));
  }

  commitScrubRef.current = (pct: any) => {
    scrubbingRef.current = false;
    setScrubPct(null);
    const duration = scrubDurationMs();
    if (!duration) return;
    seekToOffsetMs(msFromScrubPct(pct, duration));
  };

  if (!scrubCommitRef.current) {
    scrubCommitRef.current = createScrubCommit({
      onCommit: (pct: any) => commitScrubRef.current(pct),
    });
  }

  function beginScrub(event: any) {
    resetAutoplayStreak();
    // Do not setPointerCapture. On iPad Safari, capturing the range input
    // steals the gesture and pointerup never arrives, so the scrub flag stays
    // set and playback stops updating.
    scrubbingRef.current = true;
    const pct = Number(event.target.value);
    previewScrub(pct);
    scrubCommitRef.current.begin();
    scrubCommitRef.current.input(pct);
  }

  function onScrubInput(event: any) {
    scrubbingRef.current = true;
    const pct = Number(event.target.value);
    previewScrub(pct);
    scrubCommitRef.current.input(pct);
  }

  function endScrub() {
    scrubCommitRef.current.end();
  }

  async function togglePlayback() {
    resetAutoplayStreak();
    if (finishedAtRef.current != null) return;
    if (pictureHoldRef.current) return;
    // The film waits, loaded, under a pre-roll or the curator. It starts when that ends.
    if (filmHeld) return;
    if (status === "loading" || status === "error" || resumeOpen) return;
    const video = videoRef.current;
    // If the stream was cleared (pagehide / failed attach), Play re-arms via begin()
    // instead of no-op play() on an empty <video>.
    if (!video || (!video.currentSrc && !session?.stream_url && !sessionRef.current?.stream_url)) {
      await begin({ startOver: false });
      return;
    }
    if (video.paused) {
      if (isHoldingResume(sessionRef.current?.session_id)) {
        releaseResumeHold();
      }
      try {
        await video.play();
        setStatus("playing");
      } catch {
        setStatus("paused");
      }
    } else {
      startedPlayingRef.current = true;
      video.pause();
      setStatus("paused");
      sendProgress("paused", video);
    }
  }

  function handleSubtitleTimingKey(event: any): boolean {
    if (!event || isEditableShortcutTarget(event.target)) return false;
    if (event.metaKey || event.ctrlKey || event.altKey) return false;
    if (!ccOpen || activeSub === -1 || activeBurnIn) return false;
    if (event.key === "[") {
      event.preventDefault();
      stepSubDelay(-SUBTITLE_DELAY_STEP_SEC);
      return true;
    }
    if (event.key === "]") {
      event.preventDefault();
      stepSubDelay(SUBTITLE_DELAY_STEP_SEC);
      return true;
    }
    return false;
  }

  playKeyRef.current = {
    skipBy,
    togglePlayback,
    onFullscreen: toggleFullscreen,
    skipSeconds: WATCH_SKIP_SECONDS,
    handleSubtitleTimingKey,
    resetAutoplayStreak,
  };

  function enterPiP() {
    togglePictureInPicture({
      video: videoRef.current,
      doc: document,
      onShrink: shrinkOntoPageClick,
      onUnavailable: (message) =>
        toast({ id: "watch-pip-unavailable", text: message, tone: "info" }),
    });
  }

  function openPopout() {
    if (phone || !key) return;
    const href = libraryWatchPopoutPath(key);
    const features = "popup=yes,width=960,height=540,menubar=no,toolbar=no,location=no,status=no";
    const popup = window.open(href, "projectionist-library-watch", features);
    if (!popup) return;
    stopSession();
    if (onAfterPopout) onAfterPopout();
    else navigate(-1);
  }

  function shrinkOntoPageClick() {
    const from = typeof location.state?.from === "string" ? location.state.from : "";
    const next = shrinkOntoPage(videoRef.current, {
      ratingKey: key,
      returnTo: from,
      title: displayTitle(sessionRef.current),
    });
    onShrink?.(next);
  }

  function leaveWatch() {
    resetAutoplayStreak();
    setMoreOpen(false);
    stopSession();
    if (popout) {
      window.close();
      return;
    }
    navigate(-1);
  }

  function toggleFullscreen() {
    const root = document.querySelector("[data-testid='library-player']");
    toggleTheaterFullscreen(root, { video: videoRef.current });
  }

  function handleStageActivate(_event: any, _zone: any) {
    if (ended) return;
    const video = videoRef.current;
    if (pendingUnmuteRef.current && video?.muted) {
      delete video.dataset?.shrunkHoldMute;
      video.muted = false;
      pendingUnmuteRef.current = false;
      if (video.paused) video.play?.().catch(() => {});
      return;
    }
    togglePlayback();
  }

  function handleStageDoubleActivate(_event: any, zone: any) {
    const delta = skipDeltaForZone(zone);
    if (delta) {
      skipBy(delta);
      setSkipFlash(delta < 0 ? "replay_30" : "forward_30");
      window.setTimeout(() => setSkipFlash(""), 700);
      return;
    }
    toggleFullscreen();
  }

  function setPlaybackSpeed(rate: number) {
    setSpeed(rate);
    const video = videoRef.current;
    if (video && !shiftHeld) {
      try {
        video.playbackRate = rate;
      } catch {
        // Some HLS paths ignore playbackRate.
      }
    }
  }

  function setPlayerVolume(value: number) {
    const video = videoRef.current;
    const next = clampVolume(value);
    if (video) {
      video.volume = next;
      video.muted = next === 0;
    }
    setVolume(next);
    setMuted(next === 0);
  }

  function togglePlayerMute() {
    const video = videoRef.current;
    if (!video) return;
    video.muted = !video.muted;
    if (!video.muted && video.volume === 0) video.volume = 0.5;
    setMuted(video.muted);
    setVolume(video.volume);
  }

  /** C: subtitles on/off, back on with the last-used track. */
  function toggleSubtitlesQuick() {
    if (activeSub !== -1) {
      lastSubRef.current = activeSub;
      selectSubtitle({ index: -1 });
      return;
    }
    const all = [...subTracks, ...burnInTracks];
    const track =
      all.find((item) => item.index === lastSubRef.current) ||
      subTracks.find((item) => item.renderable !== false) ||
      null;
    if (track) selectSubtitle(track);
    else setCcOpen(true);
  }

  function closeWatchPanel() {
    if (curatorOpen || topMoreOpen || moreOpen || ccOpen || titleInfoOpen) {
      setWatchPanel("");
      return true;
    }
    return false;
  }

  function handleWatchKey(event: any, { toggleFullscreen: fs, bumpOsd }: any) {
    if (event?.defaultPrevented) return;
    const action = watchKeyAction(event);
    if (!action) return;
    if (action.type === "subtitleDelay") {
      if (!ccOpen || activeSub === -1 || activeBurnIn) return;
      event.preventDefault();
      stepSubDelay(action.delta);
      return;
    }
    if (action.type === "escape") {
      event.preventDefault();
      if (closeWatchPanel()) return;
      if (isDocumentFullscreen()) {
        const root = document.querySelector("[data-testid='library-player']");
        toggleTheaterFullscreen(root, { video: videoRef.current });
        return;
      }
      leaveWatch();
      return;
    }
    if (movieEndCard) return;
    event.preventDefault();
    if (action.type === "toggle") {
      if (!event.repeat) togglePlayback();
    } else if (action.type === "skip") {
      skipBy(action.seconds);
    } else if (action.type === "volume") {
      setPlayerVolume((muted ? 0 : volume) + action.delta);
      bumpOsd?.();
    } else if (action.type === "mute") {
      togglePlayerMute();
    } else if (action.type === "captions") {
      toggleSubtitlesQuick();
    } else if (action.type === "fullscreen") {
      fs?.();
    } else if (action.type === "speed2x") {
      setPlaybackSpeed(toggleDoubleSpeed(speed));
    } else if (action.type === "speedStep") {
      setPlaybackSpeed(stepPlaybackSpeed(speed, action.direction));
    } else if (action.type === "next") {
      if (nextDecision.action === "play") playNextEpisode();
    }
  }

  function handleKeyDown(event: any, { toggleFullscreen: fs, bumpOsd }: any) {
    if (stillWatchingOpenRef.current) return;
    if (isPlayShortcutBlockedTarget(event.target) || isEditableShortcutTarget(event.target)) return;
    if (isStillWatchingContinueKey(event)) resetAutoplayStreak();
    handleWatchKey(event, { toggleFullscreen: fs, bumpOsd });
  }

  const plexHref = session?.plex_watch_url || "";
  const next = session?.next_episode;
  const nextDecision = nextEpisodeEndCardAction(next, key);
  const endCardMessage = endNote || (nextDecision.action === "message" ? nextDecision.message : "");

  function playNextEpisode(options: { autoplayed?: boolean } = {}) {
    const isAuto = Boolean(options.autoplayed);
    const memberId = profileIdRef.current || String(watchProfileId() || "").trim();
    const nextStreak = isAuto ? autoplayStreakRef.current + 1 : 0;
    if (!isAuto) {
      userInteractedRef.current = true;
    }
    autoplayStreakRef.current = nextStreak;
    setAutoplayStreak(nextStreak);
    persistAutoplayStreak(memberId, showKeyRef.current, nextStreak);
    runNextEpisodeEndCard(next, key, {
      navigate: (path: any) =>
        // In place of this episode, so Back leaves the player instead of starting it again.
        navigate(path, {
          replace: true,
          state: {
            from: location.state?.from,
            autoplayNext: true,
            autoplayed: isAuto,
            autoplayStreak: nextStreak,
          },
        }),
      onMessage: setEndNote,
    });
  }

  function backToExplore() {
    resetAutoplayStreak();
    stopSession();
    runEndCardBackToExplore({ navigate });
  }
  const movieEndCard = shouldShowNewMovieEndCard({
    ended,
    mediaType: session?.media_type,
    hasError: Boolean(endNote && error),
  });
  const movieEndDetail = movieEndCard
    ? {
        title: endedMovieDetail?.title || session?.title || "",
        year: endedMovieDetail?.year ?? session?.year ?? null,
        poster_url: endedMovieDetail?.poster_url || session?.poster_url || "",
        rating_key:
          endedMovieDetail?.rating_key ||
          endedMovieDetail?.plex_rating_key ||
          session?.rating_key ||
          null,
        plex_rating_key: endedMovieDetail?.plex_rating_key || session?.rating_key || null,
        tmdb_id: endedMovieDetail?.tmdb_id ?? session?.tmdb_id ?? null,
        tvdb_id: endedMovieDetail?.tvdb_id ?? null,
        user_stars: endedMovieDetail?.user_stars ?? null,
      }
    : null;
  const movieEndNav = movieEndCard ? movieEndCardDestinations(movieEndDetail) : null;

  function openMovieMoreLikeThis() {
    setMoreOpen(false);
    stopSession();
    if (movieEndNav?.moreLikeThisPath) {
      navigate(movieEndNav.moreLikeThisPath);
      return;
    }
    navigate(ROUTES.relatedTitles);
  }

  function openMovieTitleDetail() {
    setMoreOpen(false);
    stopSession();
    if (movieEndNav?.titlePath) {
      navigate(movieEndNav.titlePath);
      return;
    }
    if (popout) {
      window.close();
      return;
    }
    navigate(-1);
  }

  const showOsd = !resumeOpen && !ended && !stillWatchingOpen;
  const playing = status === "playing";
  const showCenterPlay =
    showOsd && !playing && !error && status !== "loading" && Boolean(session) && centerPlayOn;
  const pausedFrameClean =
    Boolean(session) &&
    status === "paused" &&
    !osdOpen &&
    !centerPlayOn &&
    !resumeOpen &&
    !ended &&
    !stillWatchingOpen;
  const durationS = durationMs / 1000 || 0;
  const bufferedPct = durationS
    ? Math.min(100, Math.max(0, Math.round((bufferedEndS / durationS) * 100)))
    : 0;
  const playheadPct = scrubPctFromMs(nowMs, durationMs);
  const sliderPct = scrubPct != null ? scrubPct : playheadPct;
  const forceOsd = moreOpen || ccOpen || topMoreOpen || curatorOpen || titleInfoOpen;
  const autoplayEnabled = playbackPrefs.autoplay_next;
  const countdownSeconds = resolveAutoplayCountdownSeconds(playbackPrefs.autoplay_countdown_s);
  const introMarker = session?.markers?.intro ?? null;
  const creditsMs = upNextCreditsMs(session?.markers);
  const upNext = upNextState({
    nowMs,
    durationMs,
    hasNext: nextDecision.action === "play",
    creditsMs,
  });
  const willPromptStillWatching =
    playbackPrefsLoaded &&
    autoplayEnabled &&
    shouldPromptStillWatching({
      streak: autoplayStreak,
      stillWatchingAfter: playbackPrefs.still_watching_after,
    });
  const upNextCard =
    upNext.card &&
    !upNextDismissed &&
    !ended &&
    !resumeOpen &&
    !error &&
    !stillWatchingOpen &&
    !willPromptStillWatching;
  const shouldOpenStillWatching =
    upNext.card &&
    !upNextDismissed &&
    !ended &&
    !resumeOpen &&
    !error &&
    !stillWatchingOpen &&
    !stillWatchingTriggeredRef.current &&
    willPromptStillWatching;
  const showSkipIntro =
    !ended &&
    !resumeOpen &&
    !error &&
    !upNextCard &&
    !stillWatchingOpen &&
    skipIntroVisible({ nowMs, intro: introMarker });
  const upNextLeft = upNextSince
    ? Math.max(0, countdownSeconds - Math.floor((Date.now() - upNextSince + upNextTick * 0) / 1000))
    : countdownSeconds;
  const nextEp = next && typeof next === "object" ? next : null;
  const nextNumber = upNextEpisodeCode(nextEp);
  const nextRuntime = formatWatchDuration(nextEp?.duration_ms);
  const nextSummary = String(nextEp?.summary || "").trim();
  const nextThumb = !upNextStillFailed ? String(nextEp?.thumb || "").trim() : "";
  const watchPanel: WatchOsdPanel = curatorOpen
    ? "curator"
    : ccOpen
      ? "subs"
      : moreOpen
        ? "settings"
        : topMoreOpen
          ? "more"
          : mediaInfoOpen
            ? "info"
            : titleInfoOpen
              ? "title"
              : "";
  const titleHref = !session?.rating_key
    ? ""
    : session.media_type === "episode"
      ? libraryEpisodePath(String(session.rating_key))
      : titleDetailPath({ media_type: "movie", rating_key: session.rating_key, tmdb_id: session.tmdb_id }) || "";

  function setWatchPanel(next: WatchOsdPanel) {
    const openingCurator = next === "curator" && !curatorOpen;
    const closingCurator = curatorOpen && next !== "curator";
    const starting = pictureHoldRef.current
      ? wasPlayingRef.current
      : isHoldingResume(sessionRef.current?.session_id) ||
        // No picture yet, whatever the player says, unless you paused it.
        (!startedPlayingRef.current && status !== "paused");
    if (openingCurator && curatorSheet && starting && !resumeOpen && !ended && !error) {
      setCuratorHoldsStart(true);
    } else if (closingCurator && curatorHoldsStart) {
      uncoverStart();
    } else if (openingCurator) {
      const video = videoRef.current;
      const wasPlaying = Boolean(video ? !video.paused : status === "playing");
      const decision = watchCuratorPlaybackDecision({
        opening: true,
        isSheet: curatorSheet,
        wasPlaying,
      });
      curatorAutoPausedRef.current = decision.rememberPlaying;
      if (decision.action === "pause") {
        if (video && !video.paused) {
          video.pause();
          sendProgress("paused", video);
        }
        setStatus("paused");
      }
    } else if (closingCurator) {
      const video = videoRef.current;
      const decision = watchCuratorPlaybackDecision({
        opening: false,
        isSheet: curatorSheet,
        wasPlaying: curatorAutoPausedRef.current,
      });
      curatorAutoPausedRef.current = decision.rememberPlaying;
      if (decision.action === "resume" && video && video.paused) {
        if (isHoldingResume(sessionRef.current?.session_id)) {
          releaseResumeHold();
        }
        video
          .play?.()
          .then(() => setStatus("playing"))
          .catch(() => {});
      }
    }
    setCcOpen(next === "subs");
    setMoreOpen(next === "settings");
    setTopMoreOpen(next === "more");
    setMediaInfoOpen(next === "info");
    setTitleInfoOpen(next === "title");
    setCuratorOpen(next === "curator");
  }

  function leaveWatchTo(href: string) {
    curatorAutoPausedRef.current = false;
    setCuratorOpen(false);
    setCcOpen(false);
    setMoreOpen(false);
    setTopMoreOpen(false);
    stopSession();
    navigate(href);
  }

  async function findMoreSubtitles() {
    const key = subtitleKey;
    if (!key || subSearch.state === "loading" || subSearch.choosingId) return;
    setSubSearch({ ...SUBTITLE_SEARCH_IDLE, state: "loading" });
    let next: SubtitleSearchState;
    try {
      const found = await searchLibraryItemSubtitles(key);
      next = {
        ...SUBTITLE_SEARCH_IDLE,
        state: found.ok ? "ready" : "error",
        results: found.results || [],
        message: found.message || (found.ok ? "" : SUBTITLE_SEARCH_FAILED),
      };
    } catch {
      next = { ...SUBTITLE_SEARCH_IDLE, state: "error", message: SUBTITLE_SEARCH_FAILED };
    }
    if (subtitleKeyRef.current === key) setSubSearch(next);
  }

  async function chooseFoundSubtitle(result: SubtitleSearchResult) {
    const key = subtitleKey;
    if (!key || subSearch.choosingId) return;
    setSubSearch((prev) => ({ ...prev, choosingId: result.id, choiceNote: "", choiceFailed: false }));
    let note = "";
    let failed = false;
    try {
      const answer = await chooseLibraryItemSubtitle(key, result.id);
      if (subtitleKeyRef.current !== key) return;
      const { tracks, burnInTracks: burnIn, chosen } = chosenSubtitleTracks(answer, Date.now());
      if (answer.ok && chosen) {
        subChosenRef.current = true;
        setSubTracks(tracks);
        setBurnInTracks(burnIn);
        setSubListNote("");
        selectSubtitleRef.current(chosen);
        setSubSearch((prev) => ({
          ...prev,
          choosingId: "",
          chosenId: result.id,
          chosenTrack: chosen.index,
        }));
        return;
      }
      failed = !answer.ok;
      note = answer.message || SUBTITLE_CHOICE_FAILED;
    } catch {
      failed = true;
      note = SUBTITLE_CHOICE_FAILED;
    }
    if (subtitleKeyRef.current !== key) return;
    setSubSearch((prev) => ({ ...prev, choosingId: "", choiceNote: note, choiceFailed: failed }));
  }

  async function markWatchedNow() {
    if (!session?.rating_key || markedWatched) return;
    try {
      await setLibraryItemWatched(String(session.rating_key), true);
      setMarkedWatched(true);
    } catch {
      setMarkedWatched(false);
    }
  }

  function playNextNow() {
    upNextFiredRef.current = true;
    setUpNextDismissed(true);
    playNextEpisode({ autoplayed: false });
  }

  function continueFromStillWatching() {
    resetAutoplayStreak();
    setStillWatchingOpen(false);
    if (nextDecision.action === "play") {
      playNextNow();
      return;
    }
    const video = videoRef.current;
    if (video && video.paused) {
      video
        .play?.()
        .then(() => setStatus("playing"))
        .catch(() => {});
    }
  }

  function leaveFromStillWatching() {
    resetAutoplayStreak();
    setStillWatchingOpen(false);
    if (!popout && titleHref) {
      setMoreOpen(false);
      stopSession();
      navigate(titleHref);
      return;
    }
    leaveWatch();
  }

  function skipIntro() {
    const endMs = Number(introMarker?.end_ms);
    if (!Number.isFinite(endMs) || !(endMs > 0)) return;
    const video = videoRef.current;
    const titleDurationS = durationMs > 0 ? durationMs / 1000 : video?.duration || 0;
    const targetSec = titleDurationS > 0 ? clampTime(endMs / 1000, titleDurationS) : endMs / 1000;
    const targetMs = Math.round(targetSec * 1000);
    if (sessionRef.current?.engine && video) {
      releaseResumeHold();
      try {
        video.currentTime = targetSec;
      } catch {
        // Metadata may not be ready yet.
      }
      setNowMs(
        playheadMsFromMedia({
          currentTimeSec: targetSec,
          originMs: seekTimelineOriginRef.current,
        }),
      );
      return;
    }
    const originSec = seekTimelineOriginRef.current / 1000;
    const targetMedia = Math.max(0, targetSec - originSec);
    if (video && canLocalSeekTo(video, targetMedia) && !seekReloadArmedRef.current) {
      if (seekRestartTimerRef.current) {
        window.clearTimeout(seekRestartTimerRef.current);
        seekRestartTimerRef.current = null;
        seekRestartPendingMsRef.current = null;
      }
      if (pictureHoldRef.current) {
        releaseSeekPicture();
        setSeeking(false);
      }
      try {
        video.currentTime = targetMedia;
      } catch {
        // Some browsers reject currentTime before metadata.
      }
      setNowMs(
        playheadMsFromMedia({
          currentTimeSec: targetMedia,
          originMs: seekTimelineOriginRef.current,
        }),
      );
      return;
    }
    if (seekRestartTimerRef.current) {
      window.clearTimeout(seekRestartTimerRef.current);
      seekRestartTimerRef.current = null;
      seekRestartPendingMsRef.current = null;
    }
    if (!pictureHoldRef.current) {
      const playingMs = displayedPlayheadMs();
      seekRestoreMsRef.current = playingMs > 0 ? playingMs : Math.max(0, Math.round(nowMs));
      seekRestoreAttemptedRef.current = false;
      seekFailedRef.current = false;
      seekReloadArmedRef.current = false;
      holdSeekPicture();
    }
    try {
      latencyTrackerRef.current?.restartBegin();
    } catch {
      // never disturb playback
    }
    void applySeekRestartNow(targetMs);
  }

  function pictureInPictureOrShrink() {
    enterPiP();
  }
  const barActions = playerBarActions({
    presentation: floated ? "pip" : "stage",
    popoutWindow: popout,
    phone,
  });

  const trickplay = useTrickplay(session?.session_id, nowMs);

  const osdBar = showOsd ? (
    <LibraryPlayerOsd
      title={watchTitleBlock(session, durationMs)}
      popout={popout}
      phone={phone}
      nowMs={nowMs}
      durationMs={durationMs}
      bufferedPct={bufferedPct}
      sliderPct={sliderPct}
      playing={playing}
      panel={watchPanel}
      onPanel={setWatchPanel}
      curatorSheet={curatorSheet}
      curatorContext={buildWatchCuratorContext(session, nowMs)}
      llmConfigured={llmConfigured}
      onNavigateHref={leaveWatchTo}
      volume={volume}
      muted={muted}
      onVolume={setPlayerVolume}
      onToggleMute={togglePlayerMute}
      speed={shiftHeld ? 2 : speed}
      onSpeed={setPlaybackSpeed}
      fullscreen={isFullscreen}
      pipSupported={pipSupported}
      pipActive={pipActive}
      shrinkOntoPage={Boolean(barActions.shrinkOntoPage)}
      popOutOfWindow={Boolean(barActions.popOutOfWindow)}
      plexHref={plexHref}
      blackFrame={blackFrame}
      showNextPill={upNext.pill}
      onNext={playNextNow}
      onTitleDetails={titleHref ? () => setWatchPanel("title") : undefined}
      titleInfo={
        watchPanel === "title" && session?.rating_key ? (
          <TitleInfoPanel
            ratingKey={String(session.rating_key)}
            episode={session.media_type === "episode"}
            href={titleHref}
            onOpenPage={leaveWatchTo}
            onClose={() => setWatchPanel("")}
          />
        ) : null
      }
      onMarkWatched={session?.rating_key ? () => void markWatchedNow() : undefined}
      onMediaInfo={isOwner && session?.rating_key ? () => setWatchPanel("info") : undefined}
      markedWatched={markedWatched}
      onReport={
        session?.rating_key
          ? () => {
              setTopMoreOpen(false);
              setReportOpen(true);
            }
          : undefined
      }
      subTracks={subTracks}
      burnInTracks={burnInTracks}
      activeSub={activeSub}
      audioTracks={audioTracks}
      activeAudioId={activeAudioId}
      audioPreparingId={audioPreparingId}
      audioError={audioError}
      onSelectAudio={(track) => void selectAudioTrack(track)}
      subsState={activeSubTrack ? subs.state : "idle"}
      subsError={subs.error}
      subListNote={subListNote}
      subDelay={subDelay}
      activeBurnIn={Boolean(activeBurnIn)}
      subStyle={subStyle}
      onSubStyle={(patch) => {
        const next = normalizeSubtitleStyle({ ...subStyle, ...patch });
        setSubStyle(next);
        void patchAuthMe({ playback: playbackPatchFromSubtitleStyle(next) }).catch(() => {});
      }}
      onFindMore={subtitleKey ? () => void findMoreSubtitles() : undefined}
      subSearch={subSearch}
      onChooseFound={(result) => void chooseFoundSubtitle(result)}
      onSkipBy={skipBy}
      onTogglePlayback={togglePlayback}
      onBeginScrub={beginScrub as any}
      onEndScrub={endScrub}
      onScrubInput={onScrubInput}
      onFullscreen={toggleFullscreen}
      onPictureInPicture={pictureInPictureOrShrink}
      onLeaveWatch={leaveWatch}
      onOpenPopout={openPopout}
      onToggleBlackFrame={() => setBlackFrame(persistPlayBlackFrame(!blackFrame))}
      onSelectSubtitle={selectSubtitle}
      onDelayChange={handleSubDelayChange}
      trickplayPreview={trickplay.getPreview}
      quality={qualityMetadata}
      autoQuality={autoQuality}
      qualitySwitching={qualitySwitching}
      qualityError={qualityError}
      onSelectQuality={selectQualityOption}
      onSelectAutoQuality={selectAutoQuality}
    />
  ) : null;
  const mediaInfoStep = qualityMetadata?.available.find((step) => step.id === qualityMetadata.current);
  const osd =
    osdBar && watchPanel === "info" && isOwner && session?.rating_key ? (
      <>
        {osdBar}
        <MediaInfoPanel
          ratingKey={String(session.rating_key)}
          delivery={qualityMetadata?.delivery || ""}
          reason={session.reason || ""}
          qualityLabel={autoQuality ? `Auto · ${mediaInfoStep?.label || "Original"}` : mediaInfoStep?.label || "Original"}
          engine={Boolean(session.engine)}
          getVideo={() => videoRef.current}
          getHls={() => hlsRef.current}
          onClose={() => setWatchPanel("")}
        />
      </>
    ) : (
      osdBar
    );

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const rate = shiftHeld ? 2 : speed;
    try {
      video.defaultPlaybackRate = speed;
      video.playbackRate = rate;
      video.preservesPitch = true;
    } catch {
      // Some HLS paths ignore playbackRate.
    }
  }, [speed, shiftHeld, seekEpoch, session?.stream_url, status]);

  useEffect(() => {
    const hold = createShiftHold({
      onStart: () => {
        const video = videoRef.current;
        if (video && !video.paused) setShiftHeld(true);
      },
      onEnd: () => setShiftHeld(false),
    });
    const onDown = (event: KeyboardEvent) => {
      if (isPlayShortcutBlockedTarget(event.target) || isEditableShortcutTarget(event.target)) {
        return;
      }
      hold.keyDown(event);
    };
    const onUp = (event: KeyboardEvent) => hold.keyUp(event);
    const onBlur = () => hold.blur();
    window.addEventListener("keydown", onDown, true);
    window.addEventListener("keyup", onUp, true);
    window.addEventListener("blur", onBlur);
    return () => {
      hold.blur();
      window.removeEventListener("keydown", onDown, true);
      window.removeEventListener("keyup", onUp, true);
      window.removeEventListener("blur", onBlur);
    };
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return undefined;
    const sync = () => {
      setVolume(video.volume);
      setMuted(video.muted);
    };
    sync();
    video.addEventListener("volumechange", sync);
    return () => video.removeEventListener("volumechange", sync);
  }, [session?.stream_url, seekEpoch, status]);

  useEffect(() => {
    const video = videoRef.current;
    const syncPip = () => {
      setPipSupported(hasNativePipSupport(video, document));
      setPipActive(isVideoInPiP(video, document));
    };
    syncPip();
    if (!video) return undefined;
    video.addEventListener("enterpictureinpicture", syncPip);
    video.addEventListener("leavepictureinpicture", syncPip);
    video.addEventListener("webkitpresentationmodechanged", syncPip as EventListener);
    video.addEventListener("loadedmetadata", syncPip);
    return () => {
      video.removeEventListener("enterpictureinpicture", syncPip);
      video.removeEventListener("leavepictureinpicture", syncPip);
      video.removeEventListener("webkitpresentationmodechanged", syncPip as EventListener);
      video.removeEventListener("loadedmetadata", syncPip);
    };
  }, [session?.stream_url, seekEpoch, status]);

  useEffect(() => {
    const sync = () => setIsFullscreen(isDocumentFullscreen());
    document.addEventListener("fullscreenchange", sync);
    document.addEventListener("webkitfullscreenchange", sync);
    return () => {
      document.removeEventListener("fullscreenchange", sync);
      document.removeEventListener("webkitfullscreenchange", sync);
    };
  }, []);

  // After N consecutive autoplayed episodes with no user input, pause and ask
  // "Still watching?" instead of auto-advancing again.
  useEffect(() => {
    if (!shouldOpenStillWatching) return;
    stillWatchingTriggeredRef.current = true;
    setStillWatchingOpen(true);
    const video = videoRef.current;
    if (video && !video.paused) {
      try {
        video.pause();
      } catch {
        // ignore
      }
      sendProgress("paused", video);
    }
    setStatus("paused");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- sendProgress reads refs
  }, [shouldOpenStillWatching]);

  const continueFromStillWatchingRef = useRef<() => void>(() => {});
  useEffect(() => {
    continueFromStillWatchingRef.current = continueFromStillWatching;
  });

  useEffect(() => {
    if (!stillWatchingOpen) return undefined;
    const onStillWatchingKey = (event: KeyboardEvent) => {
      if (isEditableShortcutTarget(event.target)) return;
      if (!isStillWatchingContinueKey(event)) return;
      const target = event.target as HTMLElement | null;
      if (
        target?.closest("[data-testid='pl-still-watching-back']") &&
        (event.key === "Enter" || event.key === " ")
      ) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      continueFromStillWatchingRef.current();
    };
    window.addEventListener("keydown", onStillWatchingKey, true);
    return () => window.removeEventListener("keydown", onStillWatchingKey, true);
  }, [stillWatchingOpen]);

  // The countdown's own timer plays the next episode at zero. Firing from a
  // render-derived effect missed zero now and then (the ring read 0 and nothing
  // happened), so the timer that drives the ring also decides when it ends.
  const playNextEpisodeRef = useRef<(options?: { autoplayed?: boolean }) => void>(() => {});
  useEffect(() => {
    playNextEpisodeRef.current = playNextEpisode;
  });
  useEffect(() => {
    if (!upNextCard || !autoplayEnabled || !playbackPrefsLoaded) {
      setUpNextSince(0);
      return undefined;
    }
    let started = 0;
    const id = window.setInterval(() => {
      if (!started) started = Date.now();
      setUpNextSince((since) => since || started);
      setUpNextTick((tick) => tick + 1);
      if (!upNextFiredRef.current && Date.now() - started >= countdownSeconds * 1000) {
        upNextFiredRef.current = true;
        playNextEpisodeRef.current({ autoplayed: true });
      }
    }, 250);
    return () => {
      window.clearInterval(id);
      setUpNextSince(0);
    };
  }, [upNextCard, autoplayEnabled, playbackPrefsLoaded, countdownSeconds]);

  return (
    <div
      className={`library-watch ${phone ? "library-watch--phone" : ""} ${compact ? "library-watch--compact" : ""} ${className}`.trim()}
      data-play-phone={phone ? "true" : "false"}
      data-play-compact={compact ? "true" : "false"}
      data-play-frame={blackFrame ? "black" : "art"}
      data-center-play={showCenterPlay ? "visible" : "hidden"}
      data-up-next={stillWatchingOpen ? "still-watching" : upNextCard ? "card" : undefined}
      data-end-card={movieEndCard ? "movie" : undefined}
      data-sub-size={subStyle.size}
      data-sub-position={subStyle.position}
      data-sub-color={subStyle.color}
      data-sub-bg={subStyle.background}
      onPointerDown={() => {
        if (!stillWatchingOpenRef.current) resetAutoplayStreak();
      }}
    >
      <TheaterPlayer
        src={(() => {
          const ready = filmReadyForHandoff({
            state: session?.state,
            plan: session?.plan,
            engine: Boolean(session?.engine),
          });
          // The pre-roll is the time to get the film to its first picture, paused, underneath.
          const preload = Boolean(preroll && ready);
          const waitingOnEngine = Boolean(session?.engine && !ready && session?.plan !== "library");
          if (
            resumeOpen ||
            (ended && !movieEndCard) ||
            !session?.stream_url ||
            (preroll && !preload) ||
            (waitingOnEngine && !preload)
          ) {
            return "";
          }
          return playbackSrcForSeek(session.stream_url, seekEpoch);
        })()}
        deferPlay={filmHeld}
        // Not for a seek: its picture only arrives by playing, muted, under the still.
        startsLater={() => isHoldingResume(sessionRef.current?.session_id)}
        poster={session?.poster_url || ""}
        stageLabel={session ? `Now playing: ${displayTitle(session)}` : "Now playing"}
        className="library-player"
        blackFrame={blackFrame}
        testId="library-player"
        videoTestId="library-player-video"
        loading={status === "loading" && !resumeOpen && !preroll && !ended}
        pictureHold={pictureHold}
        holdFrame={holdFrame}
        onPictureReady={handlePictureReady}
        loadingCopy="warming the reel"
        error=""
        osd={osd}
        osdVisible={forceOsd ? true : undefined}
        onStatus={handlePlayerStatus}
        onVideoRef={handleVideoRef}
        onHlsRef={handleHlsRef}
        onHlsError={handleHlsError}
        playlistSubtitles={Boolean(session?.engine)}
        startPositionSec={playerStartPositionSec(session)}
        resumeMutedIfBlocked={continueAtMs != null}
        onAutoplayResult={(result) => {
          pendingUnmuteRef.current = Boolean(result?.unmuteOnTap && result?.playing);
        }}
        onTimeUpdate={(video) => {
          if ((video.videoWidth || 0) > 0) {
            setPictureOn(true);
            setStartTrouble("");
            retryFromStartRef.current = false;
          }
          if (!preroll) noteLogFirstFrame(video);
          const holding = isHoldingResume(sessionRef.current?.session_id) || resumeOpenRef.current;
          if (!holding && !pictureHoldRef.current && !video.paused && (video.videoWidth || 0) > 0) {
            startedPlayingRef.current = true;
          }
          if (!scrubbingRef.current && !pictureHoldRef.current && !holding) {
            setNowMs(
              playheadMsFromMedia({
                currentTimeSec: video.currentTime || 0,
                originMs: seekTimelineOriginRef.current,
              }),
            );
          }
          setDurationMs((current) =>
            stableDurationMs({
              knownMs: sessionRef.current?.duration_ms,
              mediaDurationSec: video.duration,
              originMs: seekTimelineOriginRef.current,
              currentMs: current,
            }),
          );
          const ranges = bufferedRanges(video);
          const rawBufferedEnd = ranges[ranges.length - 1]?.end || 0;
          setBufferedEndS(
            rawBufferedEnd > 0 ? rawBufferedEnd + seekTimelineOriginRef.current / 1000 : 0,
          );
          if (!scrubbingRef.current && !holding) sendProgress("playing", video);
          if (floatedRef.current && !holding) {
            onPlayheadRef.current?.({
              offsetMs: Math.round((video.currentTime || 0) * 1000),
              title: displayTitle(sessionRef.current),
            });
          }
        }}
        onEnded={() => {
          if (stillWatchingOpenRef.current) {
            sendProgress("stopped", videoRef.current);
            return;
          }
          finishedAtRef.current = playheadMsFromMedia({
            currentTimeSec: videoRef.current?.currentTime || 0,
            originMs: seekTimelineOriginRef.current,
          });
          setEnded(true);
          setMoreOpen(false);
          setTitleInfoOpen(false);
          setCuratorOpen(false);
          curatorAutoPausedRef.current = false;
          sendProgress("stopped", videoRef.current);
        }}
        onStageActivate={handleStageActivate}
        onStageDoubleActivate={handleStageDoubleActivate}
        onKeyDown={handleKeyDown}
        onOsdVisibility={onOsdVisibility}
        pausedFrameClean={pausedFrameClean}
        holdToDoubleSpeed
        bufferingEnabled={!error && !resumeOpen && !ended && !preroll}
      >
        {subPresentation.showOverlay ? (
          <SubtitleOverlay
            cues={subs.cues as any}
            getTimeSec={getSubtitleTimeSec}
            delaySec={subDelay}
            testId="library-subtitle-overlay"
          />
        ) : null}
        {preroll && !curatorHoldsStart ? (
          <PrerollStage
            src={preroll.url}
            placeRef={prerollPlaceRef}
            canSkip={Boolean(preroll.can_skip)}
            onDone={(done: { outcome?: string; reason?: string } = {}) => {
              if (done?.outcome === "played") markPreroll("preroll_played", { context: "movie" });
              else markPreroll("preroll_skipped", { reason: String(done?.reason || "error") });
              const current = sessionRef.current;
              if (current?.engine && current.session_id) {
                void readEnginePlayback(current.session_id, { handoff: true })
                  .then((fresh) => {
                    if (!fresh) return;
                    const begins = streamBegins(sessionRef.current, fresh);
                    if ("start_offset_ms" in begins) seekTimelineOriginRef.current = begins.start_offset_ms;
                    setSession((prev: any) => {
                      if (!prev || prev.session_id !== current.session_id) return prev;
                      return {
                        ...prev,
                        ...begins,
                        state: fresh.state ?? prev.state,
                        step: fresh.step ?? prev.step,
                        plan: fresh.plan ?? prev.plan,
                        reason: fresh.reason ?? prev.reason,
                        ready_at_handoff: fresh.ready_at_handoff,
                        stream_url: fresh.stream_url || fresh.master_url || prev.stream_url,
                      };
                    });
                  })
                  .catch(() => {});
              }
              setPreroll(null);
              setPictureOn(false);
              setWaitSince(Date.now());
            }}
          />
        ) : null}
        {!ended &&
        !error &&
        warmupShouldShow({
          elapsedMs: waitSince ? Date.now() - waitSince : 0,
          hasPicture: pictureOn || status === "playing",
          prerollPlaying: filmCovered || resumeOpen,
        }) ? (
          <WarmupScreen
            title={session ? displayTitle(session) : ""}
            year={session?.year ? String(session.year) : ""}
            runtime={runtimeLabel(session?.duration_ms)}
            posterUrl={session?.poster_url || ""}
            backdropUrl={session?.backdrop_url || ""}
            step={session?.step || (session?.state === "preparing" ? "probing" : "")}
            reason={startTrouble}
            elapsedMs={waitSince ? Date.now() - waitSince + waitTick * 0 : 0}
            hasPicture={pictureOn}
            choicesHeld={choicesHeld}
            onKeepWaiting={() => setChoicesHeld(true)}
            onTryAgain={tryAgain}
            onBack={leaveWatch}
          />
        ) : null}
        {showCenterPlay ? (
          <button
            type="button"
            className="theater-center-play"
            onClick={togglePlayback}
            aria-label="Play"
            data-testid="library-center-play"
            data-theater-chrome="true"
          >
            <span className="theater-center-play-glyph" aria-hidden="true">
              ▶
            </span>
          </button>
        ) : null}

        {skipChip ? (
          <div className="theater-skip-chip" role="status" data-testid="library-skip-chip">
            {skipChip}
          </div>
        ) : null}

        {shiftHeld || speed !== 1 ? (
          <span className="pl-speed-chip" data-testid="pl-speed-chip">
            {speedLabel(shiftHeld ? 2 : speed)}
          </span>
        ) : null}

        {skipFlash ? (
          <div className="pl-flash" role="status" data-testid="pl-skip-flash">
            <span className="material-symbols-outlined" aria-hidden="true">
              {skipFlash}
            </span>
            <span className="visually-hidden">
              {skipFlash === "replay_30" ? "Back 30 seconds" : "Forward 30 seconds"}
            </span>
          </div>
        ) : null}

        {showSkipIntro ? (
          <button
            type="button"
            className="pl-skip-intro"
            onClick={skipIntro}
            data-testid="pl-skip-intro"
            data-theater-chrome="true"
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              skip_next
            </span>
            Skip intro
          </button>
        ) : null}

        {upNextCard ? (
          <aside className="pl-upnext" data-testid="pl-up-next" data-theater-chrome="true">
            <div className={`pl-upnext-still${nextThumb ? " pl-upnext-still--has-img" : ""}`}>
              {nextThumb ? (
                <img
                  className="pl-upnext-still-img"
                  src={nextThumb}
                  alt=""
                  loading="eager"
                  decoding="async"
                  onError={() => setUpNextStillFailed(true)}
                  data-testid="pl-up-next-still"
                />
              ) : null}
              {autoplayEnabled && playbackPrefsLoaded ? (
                <span
                  className="pl-ring"
                  style={{ ["--pl-ring" as any]: `${(upNextLeft / countdownSeconds) * 100}%` }}
                  aria-label={`Next episode in ${upNextLeft} seconds`}
                  data-testid="pl-up-next-count"
                >
                  <span>{upNextLeft}</span>
                </span>
              ) : (
                <span className="pl-upnext-static-badge" aria-hidden="true">
                  <span className="material-symbols-outlined">skip_next</span>
                </span>
              )}
            </div>
            <div className="pl-upnext-body">
              <div className="pl-upnext-kicker-row">
                <p className="pl-upnext-kicker" data-testid="pl-up-next-kicker">
                  Up next{nextNumber ? ` · ${nextNumber}` : ""}
                </p>
                {nextRuntime ? (
                  <span className="pl-upnext-runtime" data-testid="pl-up-next-runtime">
                    {nextRuntime}
                  </span>
                ) : null}
              </div>
              <p className="pl-upnext-title">{String(nextEp?.title || "Next episode")}</p>
              {nextSummary ? (
                <p className="pl-upnext-summary" data-testid="pl-up-next-summary">
                  {nextSummary}
                </p>
              ) : null}
              <div className="pl-upnext-actions">
                <button type="button" className="td-btn-primary" onClick={playNextNow} data-testid="pl-play-now">
                  <span className="material-symbols-outlined" aria-hidden="true">
                    play_arrow
                  </span>
                  Play now
                </button>
                <button
                  type="button"
                  className="td-btn-ghost"
                  onClick={() => {
                    resetAutoplayStreak();
                    setUpNextDismissed(true);
                  }}
                  data-testid="pl-watch-credits"
                >
                  Watch credits
                </button>
              </div>
            </div>
          </aside>
        ) : null}

        {stillWatchingOpen ? (
          <aside
            className="pl-upnext pl-still-watching"
            role="dialog"
            aria-modal="false"
            aria-labelledby="pl-still-watching-title"
            data-testid="pl-still-watching"
            data-theater-chrome="true"
            onClick={(event) => {
              const target = event.target as HTMLElement | null;
              if (target?.closest("[data-testid='pl-still-watching-back']")) return;
              continueFromStillWatching();
            }}
          >
            <div className="pl-upnext-still">
              <span className="pl-still-watching-badge" aria-hidden="true">
                <span className="material-symbols-outlined">pause</span>
              </span>
            </div>
            <div className="pl-upnext-body">
              <p className="pl-upnext-kicker">
                Up next{nextNumber ? ` · ${nextNumber}` : ""}
              </p>
              <h2 id="pl-still-watching-title" className="pl-upnext-title">
                Still watching?
              </h2>
              <p className="pl-still-watching-sub">
                {nextEp?.title
                  ? `Paused before ${String(nextEp.title)}. Press any key or tap to keep going.`
                  : "Playback paused after several episodes in a row. Press any key or tap to keep going."}
              </p>
              <div className="pl-upnext-actions">
                <button
                  type="button"
                  className="td-btn-primary"
                  onClick={(event) => {
                    event.stopPropagation();
                    continueFromStillWatching();
                  }}
                  data-testid="pl-still-watching-continue"
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    play_arrow
                  </span>
                  Continue watching
                </button>
                <button
                  type="button"
                  className="td-btn-ghost"
                  onClick={(event) => {
                    event.stopPropagation();
                    leaveFromStillWatching();
                  }}
                  data-testid="pl-still-watching-back"
                >
                  Back to title
                </button>
              </div>
            </div>
          </aside>
        ) : null}

        {reportOpen ? (
          <ReportMediaIssueModal
            open={reportOpen}
            item={{ rating_key: session?.rating_key, title: session?.title, media_type: session?.media_type }}
            onClose={() => setReportOpen(false)}
          />
        ) : null}

        {resumeOpen ? (
          <div className="theater-resume-gate" data-testid="library-resume-gate">
            <div className="theater-resume-copy">
              <p className="theater-resume-kicker">Continue watching</p>
              <p className="theater-resume-title">{displayTitle(session || resumePlace)}</p>
              <p className="theater-resume-offset muted">
                From {formatClockMs(Number(session?.view_offset_ms) || Number(resumePlace?.offset_ms) || nowMs)}
              </p>
            </div>
            <div className="theater-resume-actions">
              <button
                type="button"
                className="title-cta title-cta-primary"
                disabled={startBusy}
                onClick={() => begin({ startOver: false })}
              >
                Resume
              </button>
              <button
                type="button"
                className="title-cta title-cta-ghost"
                disabled={startBusy}
                onClick={() => begin({ startOver: true })}
              >
                Start over
              </button>
            </div>
          </div>
        ) : null}

        {ended ? (
          movieEndCard ? (
            <EndCardRatingPrompt
              detail={movieEndDetail}
              onMoreLikeThis={openMovieMoreLikeThis}
              onBackToTitle={openMovieTitleDetail}
            />
          ) : (
            <div
              className="theater-end-card"
              data-testid="library-end-card"
              data-theater-chrome="true"
            >
              <p className="theater-end-kicker">That’s the reel</p>
              {endCardMessage ? (
                <p
                  className="theater-end-note"
                  role="status"
                  data-testid="library-next-episode-message"
                >
                  {endCardMessage}
                </p>
              ) : null}
              <div className="theater-resume-actions">
                {endNote && error ? (
                  <button
                    type="button"
                    className="title-cta title-cta-primary"
                    disabled={startBusy}
                    onClick={() => begin({ startOver: false })}
                  >
                    Try again
                  </button>
                ) : nextDecision.action === "play" ? (
                  <button
                    type="button"
                    className="title-cta title-cta-primary"
                    onClick={() => playNextEpisode({ autoplayed: false })}
                    data-testid="library-next-episode"
                  >
                    Next episode
                  </button>
                ) : null}
                {nextDecision.action !== "play" || (endNote && error) ? (
                  <button
                    type="button"
                    className={
                      endNote && error ? "title-cta title-cta-ghost" : "title-cta title-cta-primary"
                    }
                    onClick={leaveWatch}
                  >
                    Back to title
                  </button>
                ) : null}
                <button
                  type="button"
                  className="title-cta title-cta-ghost"
                  onClick={backToExplore}
                  data-testid="library-back-to-explore"
                >
                  Back to Explore
                </button>
              </div>
            </div>
          )
        ) : null}

        {error && !(ended && endNote) ? (
          <div
            className="live-player-status live-player-status--error"
            data-testid="library-player-error"
          >
            <p>{error}</p>
            <div className="theater-resume-actions">
              {offersCopy(error) ? (
                <button
                  type="button"
                  className="title-cta title-cta-primary"
                  disabled={startBusy}
                  onClick={() => {
                    void requestPreparedCopy(key);
                  }}
                >
                  Make a copy
                </button>
              ) : null}
              <button
                type="button"
                className="title-cta title-cta-primary"
                disabled={startBusy}
                onClick={() => begin({ startOver: retryFromStartRef.current })}
              >
                Try again
              </button>
              {plexHref ? (
                <a
                  className="title-cta title-cta-ghost"
                  href={plexHref}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Open in Plex
                </a>
              ) : null}
            </div>
          </div>
        ) : null}
      </TheaterPlayer>
    </div>
  );
}
