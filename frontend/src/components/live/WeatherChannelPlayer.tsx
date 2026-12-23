import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getLiveWeatherChannel } from "../../api/client";
import {
  activeWarning,
  availableSegments,
  captionDwellMs,
  CHYRON_SUMMARY_MS,
  chyronGroupsForBoard,
  formatWeatherClock,
  initialPlannerState,
  mapTimeLabel,
  nextWeatherSegment,
  PAYLOAD_POLL_MS,
  pickVariant,
  segmentLabel,
  weatherLayout,
  weatherSky,
  type PlannerState,
  type WeatherLayout,
} from "../../lib/weatherChannel";
import { WeatherMusicBed, type AudioLike } from "../../lib/weatherMusic";
import WeatherLocationPicker from "../weather/WeatherLocationPicker";
import TheaterPlayer from "../theater/TheaterPlayer";
import {
  AlmanacBoard,
  FiveDayBoard,
  HeadlinesBoard,
  HourlyBoard,
  NowBoard,
  RadarBoard,
  StageChyron,
  StageHeader,
  WeatherStageViewport,
  type StageKind,
} from "./weather/WeatherStage";
import { firstSentence } from "../../lib/weatherStage";
import WeatherScroll from "./weather/WeatherScroll";
import {
  AlertsBoard,
  OverviewBoard,
  RegionalBoard,
  SatelliteBoard,
  SeasonalBoard,
  WebcamsBoard,
} from "./weather/WeatherSegments";

type WeatherPayload = Record<string, any>;

export type WeatherChannelPlayerProps = {
  className?: string;
  onClose?: (...args: any[]) => void;
  /** The channel number the guide gives the Weather Channel ("Channel 07"). */
  channelNumber?: string | number | null;
};

const VOICE_GAP_MS = 1_200;
const SEGMENT_DOTS = [
  "current",
  "hourly",
  "five_day",
  "almanac",
  "headlines",
  "radar",
  "overview",
  "alerts",
  "regional",
  "satellite",
  "webcams",
  "seasonal",
];

function readWeatherLayout(): WeatherLayout {
  if (typeof window === "undefined") return "channel";
  return weatherLayout(window.innerWidth);
}

function errorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message;
  if (typeof err === "object" && err && "message" in err) {
    const message = (err as { message: unknown }).message;
    if (typeof message === "string" && message) return message;
  }
  return fallback;
}

function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(
    () =>
      typeof window !== "undefined" &&
      !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches,
  );
  useEffect(() => {
    const query = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (!query) return undefined;
    const onChange = () => setReduced(query.matches);
    query.addEventListener?.("change", onChange);
    return () => query.removeEventListener?.("change", onChange);
  }, []);
  return reduced;
}

const SEGMENT_BG: Record<string, string> = {
  current: "now",
  hourly: "hourly",
  five_day: "five-day",
  almanac: "almanac",
  radar: "radar",
  headlines: "headlines",
  overview: "overview",
  alerts: "alerts",
  regional: "regional",
  satellite: "satellite",
  webcams: "webcams",
  seasonal: "seasonal",
};

/** The iPad stage has boards for Right now and Headlines; other segments use the TV stage. */
const IPAD_BOARDS = new Set(["current", "headlines"]);

/** The first sentence of a segment's first script, as its board headline. */
function spokenHeadline(payload: WeatherPayload, segment: string): string {
  return firstSentence(payload?.scripts?.[segment]?.[0]?.text);
}

function renderBoard(
  segment: string,
  payload: WeatherPayload,
  {
    elapsedMs,
    reducedMotion,
    kind,
    now,
  }: { elapsedMs: number; reducedMotion: boolean; kind: StageKind; now: Date },
) {
  const boards = payload?.boards || {};
  const days: any[] = boards.five_day || [];
  switch (segment) {
    case "current":
      return boards.current ? (
        <NowBoard
          board={boards.current}
          days={days}
          almanac={boards.almanac}
          now={now}
          kind={kind}
        />
      ) : null;
    case "hourly":
      return <HourlyBoard hours={boards.hourly || []} />;
    case "five_day":
      return <FiveDayBoard days={days} overview={boards.overview?.text} />;
    case "almanac":
      return boards.almanac ? <AlmanacBoard board={boards.almanac} today={days[0]} /> : null;
    case "headlines":
      return <HeadlinesBoard scopes={payload?.headlines?.scopes || []} kind={kind} />;
    case "radar":
      return boards.radar ? (
        <RadarBoard
          radar={boards.radar}
          cities={boards.regional || []}
          place={String(payload?.place || "")}
          headline={firstSentence(payload?.scripts?.radar?.[0]?.text)}
          elapsedMs={elapsedMs}
          reducedMotion={reducedMotion}
        />
      ) : null;
    case "overview":
      return boards.overview ? (
        <OverviewBoard
          hours={boards.hourly || []}
          days={days}
          current={boards.current}
          air={boards.seasonal}
          text={boards.overview.text}
        />
      ) : null;
    case "alerts":
      return <AlertsBoard items={boards.alerts?.items || []} />;
    case "regional":
      return (
        <RegionalBoard
          cities={boards.regional || []}
          latitude={payload?.latitude}
          longitude={payload?.longitude}
          place={String(payload?.place || "")}
          current={boards.current}
          headline={spokenHeadline(payload, "regional")}
        />
      );
    case "satellite":
      return boards.satellite ? (
        <SatelliteBoard
          satellite={boards.satellite}
          headline={spokenHeadline(payload, "satellite")}
        />
      ) : null;
    case "webcams":
      return (
        <WebcamsBoard
          cams={boards.webcams || []}
          headline={spokenHeadline(payload, "webcams")}
          now={now}
        />
      );
    case "seasonal":
      return boards.seasonal ? (
        <SeasonalBoard
          latitude={payload?.latitude}
          seasonal={boards.seasonal}
          almanac={boards.almanac}
          today={now}
        />
      ) : null;
    default:
      return null;
  }
}

/**
 * Cable-style Weather Channel: a segment player over server-cached boards, a
 * weather-only chyron, a separate headline segment with a spoken recap between
 * weather pieces, a red bulletin bar for Warnings, server-rendered narration,
 * and a shuffled music bed that fades around each voiceover.
 */
export default function WeatherChannelPlayer({
  className = "",
  onClose,
  channelNumber = null,
}: WeatherChannelPlayerProps) {
  const [payload, setPayload] = useState<WeatherPayload | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [editingPlace, setEditingPlace] = useState(false);
  const [segment, setSegment] = useState("");
  const [upNext, setUpNext] = useState("");
  const [chromeOn, setChromeOn] = useState(false);
  const [caption, setCaption] = useState("");
  const [segmentStart, setSegmentStart] = useState(() => Date.now());
  const [now, setNow] = useState(() => Date.now());
  const [clock, setClock] = useState(() => formatWeatherClock());
  const [clockNow, setClockNow] = useState(() => Date.now());
  const [summary, setSummary] = useState("");
  const [warningAnnouncement, setWarningAnnouncement] = useState("");
  const [soundBlocked, setSoundBlocked] = useState(false);
  const reducedMotion = usePrefersReducedMotion();
  const [layout, setLayout] = useState<WeatherLayout>(readWeatherLayout);
  const layoutRef = useRef(layout);
  useEffect(() => {
    layoutRef.current = layout;
  }, [layout]);

  const payloadRef = useRef<WeatherPayload | null>(null);
  const plannerRef = useRef<PlannerState>(initialPlannerState());
  const countersRef = useRef<Record<string, number>>({});
  const versionRef = useRef<number | null>(null);
  const timerRef = useRef<number | null>(null);
  const voiceRef = useRef<HTMLAudioElement | null>(null);
  const bedRef = useRef<WeatherMusicBed | null>(null);
  const deckARef = useRef<HTMLAudioElement | null>(null);
  const deckBRef = useRef<HTMLAudioElement | null>(null);
  const announcedRef = useRef<Set<string>>(new Set());
  const startedRef = useRef(false);

  const clearTimer = () => {
    if (timerRef.current != null) window.clearTimeout(timerRef.current);
    timerRef.current = null;
  };

  const advance = useCallback(() => {
    clearTimer();
    const data = payloadRef.current;
    if (!data) return;
    const next = nextWeatherSegment(plannerRef.current, data, new Date());
    plannerRef.current = next.state;
    if (!next.segment) return;
    setUpNext(nextWeatherSegment(next.state, data, new Date()).segment);
    const picked = pickVariant(data.scripts, next.segment, countersRef.current);
    countersRef.current = picked.counters;
    const text = String(picked.variant?.text || "");
    const audioUrl = picked.variant?.audio_url ? String(picked.variant.audio_url) : "";
    setSegment(next.segment);
    setCaption(text);
    setSegmentStart(Date.now());
    const voice = voiceRef.current;
    if (audioUrl && voice && data.narration?.enabled) {
      voice.src = audioUrl;
      voice.currentTime = 0;
      const started = voice.play?.();
      if (started && typeof started.catch === "function") {
        started.catch(() => {
          setSoundBlocked(true);
          timerRef.current = window.setTimeout(advance, captionDwellMs(next.segment, text));
        });
      }
      return;
    }
    timerRef.current = window.setTimeout(advance, captionDwellMs(next.segment, text));
  }, []);

  const applyPayload = useCallback(
    (data: WeatherPayload) => {
      payloadRef.current = data;
      setPayload(data);
      if (versionRef.current !== data?.scripts_version) {
        versionRef.current = data?.scripts_version ?? null;
        countersRef.current = {};
      }
      const warning = activeWarning(data);
      const warningId = warning ? String(warning.id || warning.event) : "";
      if (warningId && !announcedRef.current.has(warningId)) {
        announcedRef.current.add(warningId);
        setWarningAnnouncement(
          `Weather bulletin: ${warning?.event} for ${warning?.area_short || "the area"}.`,
        );
      }
      if (layoutRef.current === "page") {
        startedRef.current = false;
        return;
      }
      if (!startedRef.current) {
        startedRef.current = true;
        setSummary(String(data?.chyron_summary || ""));
        advance();
      } else if (warningId && !plannerRef.current.warningsPlayed.includes(warningId)) {
        voiceRef.current?.pause();
        if (bedRef.current?.isDucked) bedRef.current.voiceEnd(performance.now());
        advance();
      }
    },
    [advance],
  );

  const loadForecast = useCallback(
    async (reset = false) => {
      if (reset) {
        setBusy(true);
        plannerRef.current = initialPlannerState();
        startedRef.current = false;
      }
      setError("");
      try {
        applyPayload((await getLiveWeatherChannel()) as WeatherPayload);
      } catch (err: unknown) {
        setError(errorMessage(err, "Weather channel unavailable."));
      } finally {
        setBusy(false);
      }
    },
    [applyPayload],
  );

  useEffect(() => {
    loadForecast(true);
    const poll = window.setInterval(() => loadForecast(false), PAYLOAD_POLL_MS);
    return () => {
      window.clearInterval(poll);
      clearTimer();
    };
  }, [loadForecast]);

  // Music bed: shuffle every file; fade around each voiceover.
  const trackKey = (payload?.music?.tracks || []).map((t: any) => t.id).join(",");
  useEffect(() => {
    const query = window.matchMedia?.("(min-width: 1024px), (min-width: 768px)");
    const onResize = () => setLayout(readWeatherLayout());
    onResize();
    window.addEventListener("resize", onResize);
    query?.addEventListener?.("change", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      query?.removeEventListener?.("change", onResize);
    };
  }, []);

  useEffect(() => {
    if (layout === "page") {
      clearTimer();
      voiceRef.current?.pause();
      startedRef.current = false;
      return;
    }
    if (payloadRef.current && !startedRef.current) {
      startedRef.current = true;
      advance();
    }
  }, [layout, advance]);

  useEffect(() => {
    if (layout === "page") return undefined;
    const tracks = payloadRef.current?.music?.tracks || [];
    if (!tracks.length) return undefined;
    const decks = [deckARef.current, deckBRef.current];
    let made = 0;
    const bed = new WeatherMusicBed({
      tracks,
      createAudio: () => (decks[made++] || new Audio()) as unknown as AudioLike,
    });
    bedRef.current = bed;
    bed.start(performance.now());
    const tick = window.setInterval(() => bed.tick(performance.now()), 100);
    const blocked = window.setTimeout(() => {
      if (bed.activeDeck.paused && !bed.isDucked) setSoundBlocked(true);
    }, 1500);
    return () => {
      window.clearInterval(tick);
      window.clearTimeout(blocked);
      bed.stop();
      bedRef.current = null;
    };
  }, [trackKey, layout]);

  useEffect(() => {
    const voice = voiceRef.current;
    if (!voice) return undefined;
    const onPlay = () => bedRef.current?.voiceStart(performance.now());
    const onDone = () => {
      bedRef.current?.voiceEnd(performance.now());
      clearTimer();
      timerRef.current = window.setTimeout(advance, VOICE_GAP_MS);
    };
    const onError = () => {
      if (bedRef.current?.isDucked) bedRef.current.voiceEnd(performance.now());
      clearTimer();
      timerRef.current = window.setTimeout(
        advance,
        captionDwellMs("", voice.dataset.caption || ""),
      );
    };
    voice.addEventListener("play", onPlay);
    voice.addEventListener("ended", onDone);
    voice.addEventListener("error", onError);
    return () => {
      voice.removeEventListener("play", onPlay);
      voice.removeEventListener("ended", onDone);
      voice.removeEventListener("error", onError);
      voice.pause();
    };
  }, [advance]);

  useEffect(() => {
    const id = window.setInterval(() => {
      setClock(formatWeatherClock());
      setClockNow(Date.now());
    }, 30_000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const id = window.setInterval(
      () => setSummary(String(payloadRef.current?.chyron_summary || "")),
      CHYRON_SUMMARY_MS,
    );
    return () => window.clearInterval(id);
  }, []);

  const animating = segment === "radar" && !reducedMotion;
  useEffect(() => {
    if (!animating) return undefined;
    const id = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(id);
  }, [animating]);

  const warning = activeWarning(payload);
  const groups = useMemo(() => chyronGroupsForBoard(payload, segment), [payload, segment]);
  const sky = weatherSky(payload);
  const kind: StageKind =
    layout === "tablet" && (!segment || IPAD_BOARDS.has(segment)) ? "ipad" : "tv";
  const board =
    payload && segment
      ? renderBoard(segment, payload, {
          elapsedMs: Math.max(0, now - segmentStart),
          reducedMotion,
          kind,
          now: new Date(clockNow),
        })
      : null;
  const narrationOn = !!payload?.narration?.enabled;
  const egress: Array<{ host: string; purpose: string }> = Array.isArray(payload?.egress)
    ? payload.egress
    : [];

  const enableSound = () => {
    setSoundBlocked(false);
    bedRef.current?.resume();
    const voice = voiceRef.current;
    if (voice?.src && voice.paused && narrationOn) voice.play?.()?.catch?.(() => {});
  };

  const dots = SEGMENT_DOTS.filter((id) => availableSegments(payload).includes(id));
  const jumpTo = (id: string) => {
    clearTimer();
    const picked = pickVariant(payload?.scripts, id, countersRef.current);
    countersRef.current = picked.counters;
    setSegment(id);
    setCaption(String(picked.variant?.text || ""));
    setSegmentStart(Date.now());
    timerRef.current = window.setTimeout(
      advance,
      captionDwellMs(id, String(picked.variant?.text || "")),
    );
  };

  // Controls show while the pointer moves or a key is pressed, then fade.
  useEffect(() => {
    if (layout === "page") return undefined;
    let timer: number | null = null;
    const wake = () => {
      setChromeOn(true);
      if (timer != null) window.clearTimeout(timer);
      timer = window.setTimeout(() => setChromeOn(false), 3_000);
    };
    window.addEventListener("pointermove", wake);
    window.addEventListener("pointerdown", wake);
    window.addEventListener("keydown", wake);
    return () => {
      if (timer != null) window.clearTimeout(timer);
      window.removeEventListener("pointermove", wake);
      window.removeEventListener("pointerdown", wake);
      window.removeEventListener("keydown", wake);
    };
  }, [layout]);

  const placePicker = editingPlace ? (
    <div className="wx-chrome-place">
      <WeatherLocationPicker
        variant="channel"
        savedPlace={payload?.location_source === "profile" ? payload?.place || "" : ""}
        source={payload?.location_source || "household"}
        householdPlace={payload?.household_place || ""}
        onSaved={() => {
          setEditingPlace(false);
          loadForecast(true);
        }}
      />
    </div>
  ) : null;

  const egressNote = (
    <footer className="wx-egress" data-testid="weather-channel-egress">
      <p>
        This channel calls{" "}
        {egress.map((row, index) => (
          <span key={row.host} title={row.purpose}>
            {row.host}
            {index < egress.length - 1 ? ", " : ""}
          </span>
        ))}
        {egress.length ? "" : "nothing yet"}. They get the place’s coordinates or name, never who is
        watching.
      </p>
      <p>
        {payload?.music?.tracks?.length
          ? `Music: ${payload.music.tracks.length} track${payload.music.tracks.length === 1 ? "" : "s"} from the owner’s folder, shuffled.`
          : payload?.muzak_note || "No soundtrack — the forecast plays without music."}{" "}
        {narrationOn
          ? "Narration: local voice on this server."
          : "Narration is off, so the forecast is captioned."}
      </p>
    </footer>
  );

  const placeButton = (
    <button
      type="button"
      className="wx-chrome-btn"
      data-testid="weather-location-toggle"
      onClick={() => setEditingPlace((open) => !open)}
    >
      {editingPlace ? "Hide place" : "Change place"}
    </button>
  );
  const closeButton = onClose ? (
    <button
      type="button"
      className="wx-chrome-btn"
      onClick={onClose}
      data-testid="weather-channel-close"
    >
      Back to Live
    </button>
  ) : null;
  const soundButton = soundBlocked ? (
    <button
      type="button"
      className="wx-chrome-btn"
      data-testid="weather-sound-on"
      onClick={enableSound}
    >
      Turn on sound
    </button>
  ) : null;

  const place = String(payload?.place || "Local conditions");

  if (layout === "page") {
    return (
      <div
        className={`weather-page weather-channel ${className}`.trim()}
        data-testid="weather-channel"
        data-layout="page"
        data-sky={sky}
        data-motion={reducedMotion ? "reduced" : "full"}
      >
        <WeatherScroll
          payload={payload}
          reducedMotion={reducedMotion}
          busy={busy}
          error={error}
          clock={clock}
          top={
            <>
              {closeButton}
              {placeButton}
            </>
          }
          placePicker={placePicker}
          footer={egressNote}
        />
        <p className="sr-only" aria-live="assertive" data-testid="weather-warning-announcement">
          {warningAnnouncement}
        </p>
      </div>
    );
  }

  const dotsNode = (
    <nav className="wx-dots" aria-label="Forecast segments" data-testid="weather-segment-dots">
      {dots.map((id) => (
        <button
          key={id}
          type="button"
          className="wx-dot"
          aria-current={id === segment ? "true" : undefined}
          aria-label={segmentLabel(payload, id)}
          onClick={() => jumpTo(id)}
        />
      ))}
    </nav>
  );

  return (
    <TheaterPlayer
      src=""
      className={`weather-channel ${className}`.trim()}
      testId="weather-channel"
      osdVisible={false}
      dataAttrs={{
        sky,
        board: segment || "empty",
        warning: warning ? "true" : "false",
        motion: reducedMotion ? "reduced" : "full",
        layout,
        chrome: chromeOn ? "on" : "off",
      }}
    >
      <div className="wx-shell">
        <WeatherStageViewport kind={kind} background={SEGMENT_BG[segment] || "panel"}>
          <div className="wx-board-slot" key={`${kind}-${segment}`}>
            {board}
          </div>
          <StageHeader place={place} clock={clock} channelNumber={channelNumber} />
          {caption ? (
            <p className="wx-caption" data-testid="weather-caption">
              {caption}
            </p>
          ) : null}
          {warning && segment !== "alerts" ? (
            <p className="wx-bulletin" data-testid="weather-bulletin-bar">
              <span className="wx-bulletin-kicker">Weather bulletin</span>
              <span>
                {warning.event} · {warning.area_short}
                {warning.ends_label ? ` · until ${warning.ends_label}` : ""}
              </span>
            </p>
          ) : (
            <StageChyron
              upNext={upNext ? segmentLabel(payload, upNext) : ""}
              groups={groups}
              dots={dotsNode}
              reducedMotion={reducedMotion}
            />
          )}
        </WeatherStageViewport>

        {busy && !payload ? <p className="wx-status">Tuning the forecast…</p> : null}
        {error ? <p className="wx-status wx-status--error">{error}</p> : null}
        {payload?.error ? <p className="wx-status">{payload.error}</p> : null}

        <div className="wx-chrome">
          {egressNote}
          <div className="wx-chrome-bar">
            {soundButton}
            {placeButton}
            {closeButton}
          </div>
          {placePicker}
        </div>
      </div>

      <p className="sr-only" aria-live="polite" data-testid="weather-chyron-summary">
        {summary}
      </p>
      <p className="sr-only" aria-live="assertive" data-testid="weather-warning-announcement">
        {warningAnnouncement}
      </p>
      <p className="sr-only" aria-live="polite">
        {segment ? `Now showing: ${segmentLabel(payload, segment)}` : ""}
      </p>
      <audio ref={deckARef} data-testid="weather-channel-muzak" preload="auto" />
      <audio ref={deckBRef} data-testid="weather-channel-muzak-next" preload="auto" />
      <audio
        ref={voiceRef}
        data-testid="weather-channel-voice"
        data-caption={caption}
        preload="auto"
      />
    </TheaterPlayer>
  );
}
