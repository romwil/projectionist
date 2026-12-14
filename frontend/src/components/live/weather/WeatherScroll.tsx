import { useEffect, useState, type ReactNode } from "react";
import { activeWarning, mapFrameIndex, mapTimeLabel } from "../../../lib/weatherChannel";
import {
  almanacDate,
  clockLabel,
  dayLength,
  dayLengthDelta,
  degrees,
  firstSentence,
  fiveDayColumns,
  hourlyChart,
  hourlyHeadline,
  peakRainIndex,
  rangeBars,
  warmestIndex,
} from "../../../lib/weatherStage";
import { WeatherMark } from "./WeatherStage";

type WeatherPayload = Record<string, any>;

const CHIPS = [
  { id: "weather-now", label: "Now" },
  { id: "weather-five-day", label: "5-day" },
  { id: "weather-radar", label: "Radar" },
  { id: "weather-headlines", label: "Headlines" },
  { id: "weather-almanac", label: "Almanac" },
];

const SCOPE_TABS: Record<string, string> = { local: "Local", national: "National", world: "World" };

/** Phone 12-hour chart (phone-top): 350×180, points 18 → 332, rain base y 170. */
function PhoneHourly({ hours }: { hours: any[] }) {
  const points = hourlyChart(hours, { x0: 18, x1: 332, top: 44, bottom: 102, base: 170, perPct: 1.1 });
  if (points.length < 2) return null;
  const rows = hours.slice(0, 12);
  const warm = warmestIndex(rows);
  const wet = peakRainIndex(rows);
  const last = points[points.length - 1];
  return (
    <svg
      className="wxp-hourly-chart"
      viewBox="0 0 350 180"
      role="img"
      aria-label={`Temperature over the next 12 hours, warmest ${degrees(rows[warm]?.temp)} at ${rows[warm]?.label}`}
      data-testid="weather-temp-curve"
    >
      <polyline points={points.map((p) => `${p.x},${p.y}`).join(" ")} />
      {warm >= 0 ? (
        <>
          <circle cx={points[warm].x} cy={points[warm].y} r="5" />
          <text x={points[warm].x} y={points[warm].y - 10} className="wxp-warm">
            {degrees(points[warm].temp)}
          </text>
        </>
      ) : null}
      {warm !== points.length - 1 ? (
        <text x={last.x} y={last.y - 10}>
          {degrees(last.temp)}
        </text>
      ) : null}
      {points.map((p, i) => (
        <rect key={i} x={p.x - 6} y={p.barY} width="12" height={p.barHeight} rx="3" />
      ))}
      <text x={points[0].x} y="176" className="wxp-axis" style={{ textAnchor: "start" }}>
        {points[0].label}
      </text>
      {wet >= 0 ? (
        <text x={points[wet].x} y="176" className="wxp-peak">
          {points[wet].precip}% · {points[wet].label}
        </text>
      ) : null}
      <text x={last.x} y="176" className="wxp-axis" style={{ textAnchor: "end" }}>
        {last.label}
      </text>
    </svg>
  );
}

/**
 * Under 768 px the forecast is one scrolling page (design/boards/weather/
 * phone-top, phone-scrolled). It does not rotate boards.
 */
export default function WeatherScroll({
  payload,
  reducedMotion,
  busy,
  error,
  clock,
  top,
  placePicker,
  footer,
}: {
  payload: WeatherPayload | null;
  reducedMotion: boolean;
  busy?: boolean;
  error?: string;
  clock: string;
  top?: ReactNode;
  placePicker?: ReactNode;
  footer?: ReactNode;
}) {
  const [radarOn, setRadarOn] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [manualFrame, setManualFrame] = useState<number | null>(null);
  const [chip, setChip] = useState("weather-now");
  const warning = activeWarning(payload);
  const boards = payload?.boards || {};
  const current = boards.current;
  const days: any[] = boards.five_day || [];
  const today = days[0];
  const scopes: any[] = (payload?.headlines?.scopes || []).filter(
    (scope: any) => scope.available !== false && (scope.items || []).length,
  );
  const headlinesOn = payload?.headlines?.enabled !== false && scopes.length > 0;
  const [scope, setScope] = useState("");
  const activeScope = scopes.find((s) => s.scope === scope) || scopes[0];
  const chips = CHIPS.filter((c) => c.id !== "weather-headlines" || headlinesOn);
  const radar = boards.radar;
  const frames: any[] = radar?.frames || [];

  useEffect(() => {
    if (!radarOn || reducedMotion) return undefined;
    const id = window.setInterval(() => setElapsed((value) => value + 250), 250);
    return () => window.clearInterval(id);
  }, [radarOn, reducedMotion]);

  const frameIndex =
    manualFrame != null
      ? Math.min(manualFrame, Math.max(0, frames.length - 1))
      : mapFrameIndex(frames.length, elapsed, reducedMotion || !radarOn);

  function jump(id: string) {
    setChip(id);
    document.getElementById(id)?.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
  }

  const cols = fiveDayColumns(days);
  const bars = rangeBars(days);
  const sunset = clockLabel(today?.sunset || boards.almanac?.sunset).replace(/ [AP]M$/, "");
  const trendArrow =
    current?.pressure_trend === "rising" ? " ↑" : current?.pressure_trend === "falling" ? " ↓" : "";

  return (
    <div className="wxp">
      <div className="wxp-top">{top}</div>
      {placePicker}
      <header className="wxp-head">
        <span className="wx-bug" data-testid="weather-bug">
          <WeatherMark />
          Projectionist Weather
        </span>
        <span className="wx-clock">
          {payload?.place || "Local conditions"} · {clock}
        </span>
      </header>

      {busy && !payload ? <p className="wxp-foot">Tuning the forecast…</p> : null}
      {error ? <p className="wxp-foot">{error}</p> : null}
      {payload?.error ? <p className="wxp-foot">{payload.error}</p> : null}
      {warning ? (
        <p className="wx-bulletin" data-testid="weather-bulletin-bar">
          <span className="wx-bulletin-kicker">Weather bulletin</span>
          <span>
            {warning.event} · {warning.area_short}
          </span>
        </p>
      ) : null}

      <section id="weather-now" className="wxp-card wxp-now" aria-label="Right now" data-testid="weather-board-current">
        <div className="wxp-now-band" aria-hidden="true" />
        <div className={`wxp-now-sun${current?.is_day === false ? " wxp-now-sun--night" : ""}`} aria-hidden="true" />
        {current ? (
          <>
            <div className="wxp-now-main">
              <span className="wxp-kicker">RIGHT NOW</span>
              <span className="wxp-now-temp" data-testid="weather-channel-now">
                {degrees(current.temp)}
              </span>
              <span className="wxp-now-sky">{current.sky}</span>
              <span className="wxp-now-feels">
                {[
                  current.feels_like != null ? `Feels like ${degrees(current.feels_like)}` : "",
                  today?.high != null ? `High ${degrees(today.high)}` : "",
                  today?.low != null ? `Low ${degrees(today.low)}` : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </div>
            <div className="wxp-now-row" data-testid="weather-instruments">
              <span>
                <span className="wxp-name">WIND</span>
                <span className="wxp-value">
                  {current.wind != null ? `${current.wind_dir || ""} ${Math.round(current.wind)}`.trim() : "—"}
                </span>
              </span>
              <span>
                <span className="wxp-name">HUMIDITY</span>
                <span className="wxp-value">{current.humidity != null ? `${Math.round(current.humidity)}%` : "—"}</span>
              </span>
              <span>
                <span className="wxp-name">PRESSURE</span>
                <span className="wxp-value">
                  {current.pressure_inhg != null ? `${Number(current.pressure_inhg).toFixed(2)}${trendArrow}` : "—"}
                </span>
              </span>
              <span>
                <span className="wxp-name">SUNSET</span>
                <span className="wxp-value">{sunset || "—"}</span>
              </span>
            </div>
          </>
        ) : (
          <p className="wxp-now-main">The forecast is still tuning.</p>
        )}
      </section>

      <section id="weather-hourly" className="wxp-card wxp-hourly" aria-label="Next 12 hours">
        <span className="wxp-kicker">NEXT 12 HOURS</span>
        <span className="wxp-hourly-headline">{hourlyHeadline(boards.hourly || [])}</span>
        <PhoneHourly hours={boards.hourly || []} />
      </section>

      <nav className="wxp-chips" aria-label="Weather sections" data-testid="weather-section-chips">
        {chips.map((c) => (
          <button
            key={c.id}
            type="button"
            className="wxp-chip"
            aria-current={chip === c.id ? "true" : undefined}
            onClick={() => jump(c.id)}
          >
            {c.label}
          </button>
        ))}
      </nav>

      <section id="weather-five-day" className="wxp-card wxp-five-day" aria-label="5-day outlook">
        <span className="wxp-kicker">5-DAY</span>
        {boards.overview?.text ? <p className="wxp-overview">{firstSentence(boards.overview.text)}</p> : null}
        <ol data-testid="weather-day-grid">
          {cols.map((col, i) => (
            <li key={`${col.name}-${i}`} className={`wxp-day${col.today ? " wxp-day--today" : ""}`}>
              <span className="wxp-day-name">{col.name}</span>
              <span className="wxp-day-rain">{col.rain.replace(" rain", "")}</span>
              <span className="wxp-day-low">{col.low}</span>
              <span className="wxp-track">
                <span className="wxp-range" style={{ left: `${bars[i].left}%`, width: `${bars[i].width}%` }} />
              </span>
              <span className="wxp-day-high">{col.high}</span>
            </li>
          ))}
        </ol>
      </section>

      {headlinesOn && activeScope ? (
        <section id="weather-headlines" className="wxp-card wxp-headlines" aria-label="Headlines">
          <span className="wxp-kicker">HEADLINES</span>
          <div className="wxp-tabs" role="tablist" aria-label="Headline scope" data-testid="weather-headline-tabs">
            {scopes.map((s) => (
              <button
                key={s.scope}
                type="button"
                role="tab"
                className="wxp-tab"
                aria-selected={s.scope === activeScope.scope}
                onClick={() => setScope(String(s.scope))}
              >
                {SCOPE_TABS[s.scope] || s.label}
              </button>
            ))}
          </div>
          <ol aria-label={`${SCOPE_TABS[activeScope.scope] || activeScope.label} headlines`}>
            {(activeScope.items || []).slice(0, 5).map((item: any, i: number) => (
              <li key={`${i}-${item.title}`} className="wxp-headline">
                <span className="wxp-headline-title">{item.title}</span>
                <span className="wxp-headline-source">{[item.source, item.age].filter(Boolean).join(" · ")}</span>
              </li>
            ))}
          </ol>
        </section>
      ) : null}

      {radar ? (
        <section id="weather-radar" className="wxp-card wxp-radar" aria-label="Radar">
          <span className="wxp-kicker">
            <b>Radar</b> · {radarOn ? "the last 90 minutes" : "tap to play the last 90 minutes"}
          </span>
          <figure
            className="wxp-radar-map"
            data-testid="weather-radar"
            data-frame={frameIndex}
            data-animating={radarOn && !reducedMotion ? "true" : "false"}
          >
            {frames.map((f, i) => (
              <img
                key={f.url}
                src={f.url}
                alt={i === frameIndex ? `Radar at ${mapTimeLabel(f.time)}` : ""}
                aria-hidden={i === frameIndex ? undefined : true}
                className={i === frameIndex ? "is-current" : undefined}
              />
            ))}
            <span
              className="wxp-radar-you"
              aria-hidden="true"
              style={{ left: `${(radar.marker?.x ?? 0.5) * 100}%`, top: `${(radar.marker?.y ?? 0.5) * 100}%` }}
            />
          </figure>
          <div className="wxp-radar-tools">
            {!radarOn ? (
              <button
                type="button"
                className="wx-chrome-btn"
                data-testid="weather-radar-play"
                onClick={() => setRadarOn(true)}
              >
                Play radar
              </button>
            ) : null}
            {frames.length > 1 ? (
              <input
                type="range"
                min={0}
                max={frames.length - 1}
                value={frameIndex}
                aria-label="Radar time"
                data-testid="weather-radar-scrubber"
                onChange={(event) => setManualFrame(Number(event.target.value))}
              />
            ) : null}
            <span className="wxp-legend" aria-label="Radar legend">
              <span>
                <span className="wx-legend-key wx-legend-key--light" />
                Light
              </span>
              <span>
                <span className="wx-legend-key wx-legend-key--moderate" />
                Moderate
              </span>
              <span>
                <span className="wx-legend-key wx-legend-key--heavy" />
                Heavy
              </span>
            </span>
          </div>
        </section>
      ) : null}

      {boards.almanac ? (
        <section id="weather-almanac" className="wxp-card wxp-almanac" aria-label="Almanac">
          <span className="wxp-kicker">
            <b>Almanac</b>
            {almanacDate(today?.date) ? ` · ${almanacDate(today?.date)}` : ""}
          </span>
          <span className="wxp-almanac-length">{dayLength(boards.almanac.day_length_min)}</span>
          <p>
            of daylight today
            {dayLengthDelta(boards.almanac.day_length_change_s) ? ` · ${dayLengthDelta(boards.almanac.day_length_change_s)}` : ""}
          </p>
          {boards.almanac.moon?.name ? <p>Moon: {boards.almanac.moon.name}</p> : null}
          {boards.almanac.trivia ? <p className="wxp-trivia">{boards.almanac.trivia}</p> : null}
        </section>
      ) : null}

      <div className="wxp-foot">{footer}</div>
    </div>
  );
}
