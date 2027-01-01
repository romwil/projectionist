import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { getLiveChannelsGuide, getLiveTuners, getPlexMachineId } from "../api/client";
import LiveGuide from "../components/live/LiveGuide";
import LivePlayer from "../components/live/LivePlayer";
import LiveSourceFilter from "../components/live/LiveSourceFilter";
import LiveTuneShare from "../components/live/LiveTuneShare";
import WeatherChannelPlayer from "../components/live/WeatherChannelPlayer";
import TuningInterstitial from "../components/theater/TuningInterstitial";
import { EmptyState, PartError, Skeleton } from "../components/states";
import AppShell from "../layouts/AppShell";
import { peekAuthSnapshot } from "../lib/authGate.js";
import { ROUTES } from "../lib/backNav.js";
import {
  appendWeatherChannel,
  isWeatherChannelId,
  liveGuideHref,
  liveProgramKey,
  normalizeGuide,
  popoutHandoff,
} from "../lib/liveChannels.js";
import { liveUserEmptyCopy } from "../lib/liveChannelsCopy.js";
import {
  GUIDE_HORIZON_CAP_HOURS,
  GUIDE_HORIZON_INITIAL_HOURS,
} from "../lib/liveGuideUx.js";
import {
  LIVE_GUIDE_WAIT_MS,
  guideStallError,
  readLiveGuideCache,
  shouldShowGuideSkeleton,
  writeLiveGuideCache,
} from "../lib/liveGuidePaint.js";
import {
  filterLiveChannels,
  liveSourceCounts,
  nextLiveSourceFilter,
  readLiveSourceFilter,
  showLiveSourceFilter,
  writeLiveSourceFilter,
  type LiveSourceFilter as SourceFilter,
} from "../lib/liveSources";
import { saveLiveStickyOsd } from "../lib/liveTuneLink.js";
import { liveTunerStripFromApi, type LiveTunerStripData, type LiveTunersApiStrip } from "../lib/liveTunerStrip";
import { plexLiveTvUrl } from "../lib/titleLinks.js";

type LivePlatformFrameProps = {
  children?: React.ReactNode;
};

function LivePlatformFrame({ children }: LivePlatformFrameProps) {
  return (
    <AppShell className="app-root live-shell" testId="live-shell" blockUntilAuth={false}>
      {children}
    </AppShell>
  );
}

type LivePageProps = {
  popout?: any;
};

/**
 * Live Channels: Guide ↔ Watch. Selecting is not tuning.
 * Guide-from-Watch keeps the same LivePlayer mounted (CSS shrink into preview) —
 * never move the `<video>` node, never start a second HLS session.
 */
export default function LivePage({ popout = false }: LivePageProps) {
  const navigate = useNavigate();
  const isOwner = Boolean(peekAuthSnapshot()?.isOwner);
  const [searchParams, setSearchParams] = useSearchParams();
  const channelParam = String(searchParams.get("channel") || "").trim();
  const modeParam = String(searchParams.get("mode") || "").trim().toLowerCase();
  const weatherMode = isWeatherChannelId(channelParam) || modeParam === "weather";

  /** False until the server has answered: only then can we say Live isn't set up. */
  const [featureKnown, setFeatureKnown] = useState(false);
  const [featureReady, setFeatureReady] = useState(false);
  const [featureOn, setFeatureOn] = useState(false);
  const [guide, setGuide] = useState(() => readLiveGuideCache());
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(() => !readLiveGuideCache()?.ready);
  const [gaveUp, setGaveUp] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [horizonHours, setHorizonHours] = useState(GUIDE_HORIZON_INITIAL_HOURS);
  const guideRef = useRef(guide);
  const settleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    guideRef.current = guide;
  }, [guide]);
  const [selectedProgram, setSelectedProgram] = useState<any | null>(null);
  const [focusedProgram, setFocusedProgram] = useState<any | null>(null);
  const [mode, setMode] = useState(() => {
    if (popout) return "watch";
    if (modeParam === "guide") return "guide";
    if (modeParam === "watch" || channelParam) return "watch";
    return "guide";
  });
  const [activeChannelId, setActiveChannelId] = useState(channelParam);
  const [sessionChannelId, setSessionChannelId] = useState(
    () => (modeParam === "watch" || channelParam ? channelParam : ""),
  );
  const [plexUrl, setPlexUrl] = useState(plexLiveTvUrl());
  /**
   * Going from Watch to the guide keeps the sound as it was. "start" is a page opened
   * straight into the guide with a channel: browsers refuse sound before a click.
   */
  const [mute, setMute] = useState<"" | "start" | "viewer">(() =>
    mode === "guide" && channelParam ? "start" : "",
  );
  const muted = mute !== "";
  const toggleMute = () => setMute((value) => (value ? "" : "viewer"));
  const [jumpSignal, setJumpSignal] = useState(0);
  const [sourceFilter, setSourceFilterState] = useState<SourceFilter>(() => readLiveSourceFilter());
  const setSourceFilter = useCallback((value: SourceFilter) => {
    setSourceFilterState(value);
    writeLiveSourceFilter(value);
  }, []);
  const sourceCounts = useMemo(() => liveSourceCounts(guide?.channels), [guide]);
  const showSources = showLiveSourceFilter(sourceCounts);
  const hasAntenna = sourceCounts.ota > 0;
  const [tunerStatus, setTunerStatus] = useState<LiveTunerStripData | null>(null);
  useEffect(() => {
    // Brand v2 tuner strip: real tuner use under the guide, refreshed every 30 s while it shows.
    if (!hasAntenna || mode !== "guide") {
      setTunerStatus(null);
      return undefined;
    }
    let alive = true;
    const load = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      getLiveTuners()
        .then((data) => {
          if (alive) setTunerStatus(liveTunerStripFromApi((data as { strip?: LiveTunersApiStrip })?.strip ?? null));
        })
        .catch(() => {
          if (alive) setTunerStatus(null);
        });
    };
    load();
    const timer = window.setInterval(load, 30_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [hasAntenna, mode]);
  const effectiveFilter: SourceFilter = showSources ? sourceFilter : "all";
  const guideForGrid = useMemo(() => {
    if (!guide || effectiveFilter === "all") return guide;
    return { ...guide, channels: filterLiveChannels(guide.channels, effectiveFilter) };
  }, [guide, effectiveFilter]);

  const loadGuide = useCallback(
    async ({ silent = false, hours = horizonHours }: { silent?: boolean; hours?: number } = {}) => {
      if (!silent && !guideRef.current?.ready) setLoading(true);
      try {
        const snapshot = await getLiveChannelsGuide({
          hours: Math.min(GUIDE_HORIZON_CAP_HOURS, Math.max(GUIDE_HORIZON_INITIAL_HOURS, hours)),
          timeoutMs: LIVE_GUIDE_WAIT_MS,
        });
        const enabled = Boolean(snapshot?.enabled);
        setFeatureKnown(true);
        setFeatureOn(enabled);
        const emptyLineup =
          snapshot?.reason === "lineup_missing" ||
          snapshot?.reason === "tunarr_url_missing" ||
          snapshot?.reason === "no_lineup";
        setFeatureReady(enabled && !emptyLineup);
        if (!enabled) {
          setGuide(null);
          setError("");
          setLoading(false);
          return;
        }
        const model = appendWeatherChannel(normalizeGuide(snapshot));
        if (model?.ready) {
          if (!model.projectionistWarming) {
            writeLiveGuideCache(model);
          }
          setGuide(model);
          setError("");
          setActiveChannelId((current) => current || model?.channels?.[0]?.id || "");
        } else if (guideRef.current?.ready) {
          setGuide((current: any) => (current?.ready ? { ...current, stale: true } : current));
        } else {
          setGuide(model);
        }
        if (!silent) {
          getPlexMachineId()
            .catch(() => "")
            .then((machineId) => setPlexUrl(plexLiveTvUrl(machineId)));
        }
      } catch (err: any) {
        if (!guideRef.current?.ready) {
          setError((err as { message?: string }).message || "Could not load the live guide.");
        }
      } finally {
        setLoading(false);
      }
    },
    [horizonHours],
  );

  useEffect(() => {
    loadGuide({ hours: horizonHours });
  }, [loadGuide, horizonHours, attempt]);

  function tryAgain() {
    setGaveUp(false);
    setError("");
    setLoading(true);
    setAttempt((n) => n + 1);
  }

  useEffect(() => {
    if (guide?.ready) {
      if (settleTimerRef.current) {
        clearTimeout(settleTimerRef.current);
        settleTimerRef.current = null;
      }
      return undefined;
    }
    if (settleTimerRef.current) return undefined;
    settleTimerRef.current = setTimeout(() => setGaveUp(true), LIVE_GUIDE_WAIT_MS);
    return () => {
      if (settleTimerRef.current) {
        clearTimeout(settleTimerRef.current);
        settleTimerRef.current = null;
      }
    };
  }, [guide?.ready, attempt]);

  useEffect(() => {
    if (!gaveUp || guide?.ready) return;
    if (!loading && !guide?.warming) return;
    setLoading(false);
    setGuide((current: any) =>
      current?.ready ? current : current ? { ...current, warming: false, stale: false } : current,
    );
    setError((current) => current || guideStallError({ guide: null, gaveUp: true }));
  }, [gaveUp, guide?.ready, guide?.warming, loading]);

  const guideWarming = Boolean(guide?.warming);
  const guideStale = Boolean(guide?.stale);
  const projectionistWarming = Boolean(guide?.projectionistWarming);
  useEffect(() => {
    if (gaveUp) return undefined;
    if (guide?.ready && !projectionistWarming) return undefined;
    if (!guideWarming && !guideStale && !projectionistWarming) return undefined;
    const timer = setInterval(() => {
      loadGuide({ silent: true });
    }, 1500);
    return () => clearInterval(timer);
  }, [gaveUp, guide?.ready, guideWarming, guideStale, projectionistWarming, loadGuide]);

  useEffect(() => {
    if (popout) return;
    if (modeParam === "guide") setMode("guide");
    else if (modeParam === "watch") setMode("watch");
  }, [modeParam, popout]);

  // Follow the address bar only when it changes. After a tune it is a moment behind, and
  // following it then would tune the old channel again, then the new one a second time.
  const seenChannelParamRef = useRef(channelParam);
  useEffect(() => {
    if (seenChannelParamRef.current === channelParam) return;
    seenChannelParamRef.current = channelParam;
    if (channelParam && channelParam !== activeChannelId) {
      setActiveChannelId(channelParam);
      setSelectedProgram(null);
      if (!popout && modeParam !== "guide") {
        setMode("watch");
        setSessionChannelId(channelParam);
      }
    }
  }, [channelParam, activeChannelId, popout, modeParam]);

  const channels = guide?.channels || [];
  const activeChannel = useMemo(
    () => channels.find((c: any) => c.id === activeChannelId) || channels[0] || null,
    [channels, activeChannelId],
  );
  const sessionChannel = useMemo(
    () => channels.find((c: any) => c.id === sessionChannelId) || null,
    [channels, sessionChannelId],
  );

  function handleTune(channelId: any, program: any = null) {
    const id = String(channelId || "").trim();
    if (!id) return;
    const withMeta =
      program && typeof program === "object"
        ? {
            ...program,
            year: program.year ?? program.Year ?? null,
            channel_name: activeChannel?.name,
            channel_number: activeChannel?.number,
          }
        : null;
    setActiveChannelId(id);
    setSessionChannelId(id);
    setSelectedProgram(withMeta);
    setMode("watch");
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("channel", id);
        next.set("mode", "watch");
        return next;
      },
      { replace: true },
    );
  }

  function handleChannelChange(channelId: any) {
    handleTune(channelId, null);
  }

  const selectedProgramKey = liveProgramKey(activeChannel?.id || activeChannelId, selectedProgram);

  useEffect(() => {
    if (!activeChannel?.id || mode !== "watch") return;
    const nowTitle = String(
      selectedProgram?.title || activeChannel?.now?.title || "",
    ).trim();
    saveLiveStickyOsd({
      channelId: activeChannel.id,
      channelName: String(activeChannel.name || "Live"),
      nowTitle,
      year: selectedProgram?.year ?? activeChannel?.now?.year ?? null,
    });
    window.dispatchEvent(new Event("projectionist:live-sticky"));
  }, [activeChannel, mode, selectedProgram]);

  function openPopout() {
    const channelId = activeChannel?.id || activeChannelId;
    const { popoutHref } = popoutHandoff(channelId);
    const features =
      "popup=yes,width=960,height=540,menubar=no,toolbar=no,location=no,status=no";
    const popup = window.open(popoutHref, "projectionist-live-tv", features);
    if (!popup) return;
    setMode("guide");
    setSessionChannelId("");
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        const id = String(channelId || "").trim();
        if (id) next.set("channel", id);
        next.set("mode", "guide");
        return next;
      },
      { replace: true },
    );
  }

  function goGuideMode({ fromWatch = false }: { fromWatch?: boolean } = {}) {
    if (fromWatch && (sessionChannelId || mode === "watch")) {
      setSessionChannelId(activeChannelId || sessionChannelId);
    }
    setMode("guide");
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("mode", "guide");
        return next;
      },
      { replace: true },
    );
  }

  function goFullscreenWatch() {
    const id = sessionChannelId || activeChannelId;
    if (!id) return;
    setMode("watch");
    setMute((value) => (value === "start" ? "" : value));
    setActiveChannelId(id);
    setSearchParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("channel", id);
        next.set("mode", "watch");
        return next;
      },
      { replace: true },
    );
  }

  const guideFromWatch = mode === "guide" && Boolean(sessionChannelId) && !popout;

  useEffect(() => {
    if (popout) return undefined;
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return;
      if ((event.key === "f" || event.key === "F") && !event.metaKey && !event.ctrlKey && !event.altKey) {
        if (mode === "guide" && showSources) {
          event.preventDefault();
          setSourceFilter(nextLiveSourceFilter(effectiveFilter));
        }
      } else if (event.key === "g" || event.key === "G") {
        if (mode === "watch") {
          event.preventDefault();
          goGuideMode({ fromWatch: true });
        }
      } else if (event.key === "Escape" && guideFromWatch) {
        event.preventDefault();
        goFullscreenWatch();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const stallMessage = guideStallError({ guide, gaveUp, error });
  const guidePending = shouldShowGuideSkeleton({
    guide,
    error: stallMessage,
    loading,
    gaveUp,
  });
  const empty =
    featureKnown && (!featureOn || (!guidePending && !stallMessage && !guide?.ready))
      ? liveUserEmptyCopy({
          featureOn,
          featureReady,
          guideReady: Boolean(guide?.ready),
          isOwner,
        })
      : null;
  function withPlatformNav(node: any) {
    if (popout) return node;
    return <LivePlatformFrame>{node}</LivePlatformFrame>;
  }

  if (empty) {
    const ctaTo = empty.ctaTo === "admin" ? ROUTES.admin : ROUTES.chat;
    return withPlatformNav(
      <main id="main" tabIndex={-1} className="live-page live-page--empty" data-testid="live-page">
        <div className="live-empty-card" data-testid={empty.testId}>
          <p className="live-eyebrow">{empty.eyebrow}</p>
          <EmptyState
            title={empty.title}
            body={empty.body}
            isOwner={isOwner}
            actionLabel={empty.ctaLabel}
            actionTo={ctaTo}
            testId={`${empty.testId}-kit`}
          />
        </div>
      </main>,
    );
  }

  const playerChannel = mode === "watch" ? activeChannel : sessionChannel || activeChannel;
  const showPlayer = Boolean(
    (mode === "watch" || guideFromWatch) && playerChannel && !weatherMode,
  );

  return withPlatformNav(
    <main
      id="main"
      tabIndex={-1}
      className={`live-page${popout ? " live-page--popout" : ""}${
        mode === "watch" ? " live-page--watch" : " live-page--guide"
      }${guideFromWatch ? " live-page--guide-watching" : ""}`}
      data-testid={popout ? "live-watch-page" : "live-page"}
      data-mode={mode}
      data-guide-watching={guideFromWatch ? "true" : undefined}
    >
      <header className="live-chrome" data-testid="live-chrome">
        <div className="live-chrome-brand">
          {popout ? (
            <>
              <span className="live-chrome-home">Projectionist</span>
              <span className="live-chrome-sep" aria-hidden="true">
                /
              </span>
            </>
          ) : null}
          <h1 className="live-chrome-title">Live</h1>
        </div>

        <div className="live-chrome-actions">
          {!popout ? (
            <div className="live-mode-toggle" role="group" aria-label="Guide or Watch">
              <button
                type="button"
                className={mode === "guide" ? "is-active" : ""}
                data-testid="live-mode-guide"
                onClick={() => goGuideMode({ fromWatch: mode === "watch" })}
              >
                Guide
              </button>
              <button
                type="button"
                className={mode === "watch" ? "is-active" : ""}
                data-testid="live-mode-watch"
                onClick={() => {
                  if (guideFromWatch) goFullscreenWatch();
                  else if (activeChannel) handleTune(activeChannel.id, focusedProgram);
                }}
              >
                Watch
              </button>
            </div>
          ) : (
            <Link
              to={liveGuideHref(activeChannel?.id)}
              className="ghost live-chrome-link"
              data-testid="live-open-guide"
              onClick={(event) => {
                if (window.opener && !window.opener.closed) {
                  event.preventDefault();
                  window.opener.focus();
                  try {
                    window.opener.location.href = liveGuideHref(activeChannel?.id);
                  } catch {
                    navigate(ROUTES.live);
                  }
                }
              }}
            >
              Guide
            </Link>
          )}

          {!popout && mode === "guide" && showSources ? (
            <LiveSourceFilter value={effectiveFilter} counts={sourceCounts} onChange={setSourceFilter} />
          ) : null}

          <div className="live-chrome-secondary" role="group" aria-label="Also watch">
            {mode === "guide" && !popout ? (
              <button
                type="button"
                className="live-chrome-text-btn"
                data-testid="live-header-jump-now"
                onClick={() => setJumpSignal((n) => n + 1)}
              >
                Jump to now
              </button>
            ) : null}
            {!popout ? (
              <Link
                to="/remote"
                className="live-chrome-text-btn"
                data-testid="live-open-remote"
              >
                Remote
              </Link>
            ) : null}
            {!popout ? (
              <LiveTuneShare
                channelId={activeChannel?.id || activeChannelId}
                channelName={activeChannel?.name || ""}
                iconOnly
              />
            ) : null}
            {!popout && mode === "watch" ? (
              <button
                type="button"
                className="live-chrome-icon-btn"
                data-testid="live-popout"
                onClick={openPopout}
                disabled={!activeChannel}
                aria-label="Pop out TV window"
                data-tooltip="Pop out"
                title="Pop out"
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  open_in_new
                </span>
              </button>
            ) : null}

            {mode === "watch" ? (
            <a
              className="live-chrome-icon-btn"
              href={plexUrl}
              target="_blank"
              rel="noreferrer"
              data-testid="live-plex-secondary"
              aria-label="Also in Plex Live TV"
              data-tooltip="Plex Live TV"
              title="Same stations may appear in Plex Live TV when you set that up yourself."
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                live_tv
              </span>
            </a>
            ) : null}
          </div>
        </div>
      </header>

      <TuningInterstitial
        active={guidePending && !weatherMode}
        title="Tuning in"
        testId="live-tuning-in"
        className="live-tuning-in"
      />

      {stallMessage ? (
        <PartError
          cause={stallMessage}
          isOwner={isOwner}
          onRetry={tryAgain}
          testId="live-guide-error"
          retryTestId="live-guide-retry"
        />
      ) : null}

      {guidePending && !weatherMode ? (
        <div className="live-guide-skeleton" data-testid="live-guide-skeleton" aria-busy="true">
          <Skeleton kind="row" count={6} testId="live-guide-skeleton-rows" label="Tuning in" />
        </div>
      ) : weatherMode ? (
        <WeatherChannelPlayer
          channelNumber={channels.find((channel: any) => channel?.kind === "weather")?.number ?? null}
          onClose={() => {
            setSearchParams((prev) => {
              const next = new URLSearchParams(prev);
              next.delete("channel");
              next.set("mode", "guide");
              return next;
            });
            setMode("guide");
            setSessionChannelId("");
          }}
        />
      ) : (
        <>
          {showPlayer ? (
            <div
              className={`live-player-slot${
                guideFromWatch ? " live-player-slot--preview" : " live-player-slot--stage"
              }`}
              data-testid="live-player-slot"
              data-preview={guideFromWatch ? "true" : undefined}
            >
              {guideFromWatch ? (
                <span className="live-guide-preview-watching-badge" data-testid="live-watching-badge">
                  ● WATCHING · LIVE VIDEO
                </span>
              ) : null}
              {guideFromWatch ? (
                <button
                  type="button"
                  className="live-preview-mute"
                  data-testid="live-preview-mute"
                  aria-pressed={!muted}
                  aria-label={muted ? "Unmute preview" : "Mute preview"}
                  onClick={toggleMute}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    {muted ? "volume_off" : "volume_up"}
                  </span>
                  <span className="live-preview-mute-label">{muted ? "muted" : "sound on"}</span>
                </button>
              ) : null}
              <LivePlayer
                channel={playerChannel}
                channels={channels}
                selectedProgram={selectedProgram}
                onChannelChange={handleChannelChange}
                compact={popout || guideFromWatch}
                className={guideFromWatch ? "live-player--guide-preview" : ""}
                muted={muted}
                onToggleMute={toggleMute}
                previewLayout={guideFromWatch}
                onOpenGuide={!popout && !guideFromWatch ? () => goGuideMode({ fromWatch: true }) : undefined}
              />
            </div>
          ) : null}

          {mode === "guide" && !popout ? (
            <LiveGuide
              guide={guideForGrid}
              showSources={showSources}
              tunerStatus={tunerStatus}
              selectedChannelId={activeChannel?.id || ""}
              selectedProgramKey={selectedProgramKey}
              horizonHours={horizonHours}
              onExtendHorizon={(hours) => setHorizonHours(hours)}
              onSelectChannel={setActiveChannelId}
              onFocusProgram={(_id, program) => setFocusedProgram(program)}
              onTune={(id, program) => handleTune(id, program as any)}
              watching={guideFromWatch}
              watchingChannelId={sessionChannelId}
              onBackFullscreen={goFullscreenWatch}
              jumpSignal={jumpSignal}
            />
          ) : null}
        </>
      )}
    </main>,
  );
}
