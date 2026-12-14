import { useEffect, useRef, useState, type ReactNode } from "react";
import { mapFrameIndex, mapTimeLabel } from "../../../lib/weatherChannel";
import {
  almanacDate,
  compassDegrees,
  dayLength,
  dayLengthDelta,
  daylight as daylightOf,
  degrees,
  firstSentence,
  fiveDayColumns,
  hourlyChart,
  hourlyHeadline,
  IPAD_STAGE,
  moonShadowOffset,
  nextMoon,
  peakRainIndex,
  pressureNote,
  stageScale,
  sunOnArc,
  TV_STAGE,
  visibilityNote,
  warmestIndex,
} from "../../../lib/weatherStage";

/**
 * The Weather Channel's fixed stages (design/specs/weather.md §1): every board
 * is laid out at its authored stage pixels (1920×1080 TV, 1194×834 iPad) and
 * the whole stage is scaled uniformly to fit, letterboxed with the sky.
 */

type Row = Record<string, any>;
export type StageKind = "tv" | "ipad";

const STAGES = { tv: TV_STAGE, ipad: IPAD_STAGE } as const;

export function WeatherStageViewport({
  kind,
  background,
  children,
}: {
  kind: StageKind;
  background: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [box, setBox] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    const read = () => setBox({ width: node.clientWidth, height: node.clientHeight });
    read();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(read) : null;
    observer?.observe(node);
    window.addEventListener("resize", read);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", read);
    };
  }, []);
  const stage = STAGES[kind];
  const scale = box.width ? stageScale(box.width, box.height, stage) : 0;
  const x = (box.width - stage.width * scale) / 2;
  const y = (box.height - stage.height * scale) / 2;
  return (
    <div
      ref={ref}
      className={`wx-viewport wx-bg--${background}`}
      data-testid="weather-board-stage"
      data-stage={kind}
      data-scale={scale ? scale.toFixed(4) : undefined}
    >
      <div
        className={`wx-stage wx-stage--${kind} wx-bg--${background}`}
        style={{
          transform: `translate(${x}px, ${y}px) scale(${scale || 0.0001})`,
          visibility: scale ? undefined : "hidden",
        }}
      >
        {children}
      </div>
    </div>
  );
}

/** The booth-projector mark in the channel bug (design/brand/mark-small.svg). */
export function WeatherMark() {
  return (
    <svg className="wx-mark" viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <circle cx="5.5" cy="6" r="4.5" fill="currentColor" />
      <circle cx="5.5" cy="6" r="1.1" className="wx-mark-cut" />
      <rect x="2" y="10" width="8.5" height="3.5" rx="1" fill="currentColor" />
      <rect x="10.5" y="10.75" width="2.5" height="2" rx=".5" fill="currentColor" />
      <polygon points="13,10.75 15.5,9.6 15.5,13.9 13,12.75" fill="currentColor" opacity=".55" />
    </svg>
  );
}

export function StageHeader({
  place,
  clock,
  channelNumber,
}: {
  place: string;
  clock: string;
  channelNumber?: string | number | null;
}) {
  const number =
    channelNumber != null && channelNumber !== "" ? String(channelNumber).padStart(2, "0") : "";
  return (
    <header className="wx-head">
      <span className="wx-head-left">
        <span className="wx-bug" data-testid="weather-bug">
          <WeatherMark />
          Projectionist Weather
        </span>
        {number ? <span className="wx-channel">Channel {number}</span> : null}
      </span>
      <span className="wx-clock" data-testid="weather-stage-clock">
        {place} · {clock}
      </span>
    </header>
  );
}

export type ChyronGroup = { group: string; items: string[] };

export function StageChyron({
  upNext,
  groups,
  dots,
  reducedMotion,
}: {
  upNext: string;
  groups: ChyronGroup[];
  dots: ReactNode;
  reducedMotion: boolean;
}) {
  const [swap, setSwap] = useState(0);
  useEffect(() => {
    if (!reducedMotion || groups.length < 2) return undefined;
    const id = window.setInterval(() => setSwap((n) => n + 1), 8_000);
    return () => window.clearInterval(id);
  }, [reducedMotion, groups.length]);
  const run = (list: ChyronGroup[], copy: number) =>
    list.map((group) => (
      <span key={`${copy}-${group.group}`} className="wx-line-group">
        <span className="wx-line-label">{group.group}</span>
        {group.items.join(" · ")}
      </span>
    ));
  const shown = reducedMotion && groups.length ? [groups[swap % groups.length]] : groups;
  return (
    <footer className="wx-chyron" data-testid="weather-chyron">
      {upNext ? <span className="wx-upnext">Up next · {upNext}</span> : null}
      <span className="wx-line" data-motion={reducedMotion ? "swap" : "scroll"}>
        <span className="wx-line-track">
          <span className="wx-line-run">{run(shown, 0)}</span>
          {reducedMotion ? null : (
            <span className="wx-line-run" aria-hidden="true">
              {run(shown, 1)}
            </span>
          )}
        </span>
      </span>
      {dots}
    </footer>
  );
}

/* ---------------------------------------------------------------- TV boards */

function Kicker({ children }: { children: ReactNode }) {
  return <span className="wx-kicker">{children}</span>;
}

function Instrument({
  name,
  value,
  note,
  compass,
}: {
  name: string;
  value: string;
  note: string;
  compass?: number | null;
}) {
  return (
    <div className="wx-card">
      <span className="wx-card-name">{name}</span>
      <span className="wx-card-value">{value}</span>
      <span className="wx-card-note">{note}</span>
      {compass != null ? (
        <svg className="wx-compass" viewBox="0 0 64 64" aria-hidden="true">
          <circle cx="32" cy="32" r="28" />
          <path d="M32 8 L40 36 L32 30 L24 36 Z" transform={`rotate(${compass} 32 32)`} />
        </svg>
      ) : null}
    </div>
  );
}

function instruments(board: Row, short: boolean) {
  const gusts = Number(board.gusts);
  const wind = Number(board.wind);
  return [
    {
      name: "Wind",
      value: board.wind != null ? `${board.wind_dir || ""} ${Math.round(wind)}`.trim() : "—",
      note: Number.isFinite(gusts) && gusts > wind ? `gusts to ${Math.round(gusts)} mph` : "mph",
      compass: short ? null : compassDegrees(board.wind_dir),
    },
    {
      name: "Humidity",
      value: board.humidity != null ? `${Math.round(board.humidity)}%` : "—",
      note: board.dew_point != null ? `dew point ${degrees(board.dew_point)}` : "",
    },
    {
      name: "Pressure",
      value: board.pressure_inhg != null ? `${Number(board.pressure_inhg).toFixed(2)} in` : "—",
      note: pressureNote(board.pressure_trend, short),
    },
    {
      name: "Visibility",
      value: board.visibility_mi != null ? `${Math.round(Number(board.visibility_mi))} mi` : "—",
      note: visibilityNote(board.visibility_mi, short),
    },
  ];
}

function feelsLine(board: Row, today: Row | undefined) {
  const parts = [];
  if (board.feels_like != null) parts.push(`Feels like ${degrees(board.feels_like)}`);
  if (today?.high != null) parts.push(`High ${degrees(today.high)}`);
  if (today?.low != null) parts.push(`Low ${degrees(today.low)}`);
  return parts.join(" · ");
}

function DaylightArc({ fraction, big }: { fraction: number; big: boolean }) {
  const sun = sunOnArc(fraction);
  return (
    <svg className="wx-arc" viewBox="0 0 420 140" aria-hidden="true">
      <path d="M10 130 Q210 -50 410 130" className="wx-arc-path" strokeWidth={big ? 3 : 4} />
      <circle cx={sun.x} cy={sun.y} r={big ? 14 : 16} className="wx-arc-sun" />
      <line x1="0" y1="130" x2="420" y2="130" className="wx-arc-ground" strokeWidth={big ? 2 : 3} />
    </svg>
  );
}

export function NowBoard({
  board,
  days,
  almanac,
  now,
  kind,
}: {
  board: Row;
  days: Row[];
  almanac?: Row | null;
  now: Date;
  kind: StageKind;
}) {
  const today = days?.[0];
  const short = kind === "ipad";
  const light = daylightOf(
    today?.sunrise || almanac?.sunrise,
    today?.sunset || almanac?.sunset,
    now,
  );
  const night = board.is_day === false;
  return (
    <div className="wx-board wx-board--now" data-testid="weather-board-current">
      <div className="wx-sky-band wx-sky-band--2" aria-hidden="true" />
      <div className="wx-sky-band wx-sky-band--3" aria-hidden="true" />
      <div className={`wx-sun${night ? " wx-sun--night" : ""}`} aria-hidden="true" />
      <section className="wx-now" aria-label="Current conditions">
        <Kicker>Right now</Kicker>
        <span className="wx-now-temp" data-testid="weather-channel-now">
          {degrees(board.temp)}
        </span>
        <span className="wx-now-sky">{board.sky}</span>
        <span className="wx-now-feels">{feelsLine(board, today)}</span>
      </section>
      <section
        className="wx-instruments"
        aria-label="Instruments"
        data-testid="weather-instruments"
      >
        {instruments(board, short).map((row) => (
          <Instrument key={row.name} {...row} />
        ))}
      </section>
      {light ? (
        <section className="wx-daylight" aria-label="Daylight" data-testid="weather-daylight-arc">
          <DaylightArc fraction={light.fraction} big={!short} />
          <span className="wx-daylight-text">
            <span>
              {short
                ? `Sunrise ${light.rise.replace(/ [AP]M$/, "")} · Sunset ${light.set.replace(/ [AP]M$/, "")}`
                : `Sunrise ${light.rise} · Sunset ${light.set}`}
            </span>
            <span className="wx-muted">{short ? light.shortNote : light.note}</span>
          </span>
        </section>
      ) : null}
    </div>
  );
}

export function HourlyBoard({ hours }: { hours: Row[] }) {
  const points = hourlyChart(hours);
  const warm = warmestIndex(hours.slice(0, 12));
  const wet = peakRainIndex(hours.slice(0, 12));
  const first = points[0];
  const last = points[points.length - 1];
  const summary =
    first && last && warm >= 0
      ? `Temperature from ${degrees(first.temp)} at ${hours[0]?.label} to ${degrees(last.temp)} by ${
          hours[points.length - 1]?.label
        }${wet >= 0 ? `; rain chance peaks at ${points[wet].precip} percent at ${hours[wet]?.label}` : ""}`
      : "Temperature over the next 12 hours";
  return (
    <div className="wx-board wx-board--hourly" data-testid="weather-board-hourly">
      <section className="wx-title" aria-label="Next 12 hours">
        <Kicker>The next 12 hours</Kicker>
        <span className="wx-headline wx-headline--60">{hourlyHeadline(hours)}</span>
      </section>
      <svg
        className="wx-hourly-chart"
        role="img"
        aria-label={summary}
        viewBox="0 0 1920 940"
        width="1920"
        height="940"
        data-testid="weather-temp-curve"
      >
        <polyline className="wx-curve" points={points.map((p) => `${p.x},${p.y}`).join(" ")} />
        {points.map((p, i) => (
          <g key={`t${i}`}>
            <circle cx={p.x} cy={p.y} r="9" className={i === warm ? "wx-dot-sun" : "wx-dot-ink"} />
            <text x={p.x} y={p.y - 24} className="wx-chart-temp">
              {degrees(p.temp)}
            </text>
          </g>
        ))}
        <line x1="100" y1="860" x2="1820" y2="860" className="wx-chart-base" />
        {points.map((p, i) => (
          <g key={`r${i}`}>
            <rect
              x={p.x - 22}
              y={p.barY}
              width="44"
              height={p.barHeight}
              rx="6"
              className="wx-rain-bar"
            />
            <text x={p.x} y="900" className="wx-chart-hour">
              {p.label}
            </text>
          </g>
        ))}
        <text x="100" y="700" className="wx-chart-key">
          CHANCE OF RAIN
        </text>
        {wet >= 0 ? (
          <text x={points[wet].x} y={points[wet].barY - 16} className="wx-chart-peak">
            {points[wet].precip}%
          </text>
        ) : null}
      </svg>
    </div>
  );
}

export function FiveDayBoard({ days, overview }: { days: Row[]; overview?: string }) {
  const cols = fiveDayColumns(days);
  return (
    <div className="wx-board wx-board--five-day" data-testid="weather-board-five_day">
      <section className="wx-title" aria-label="5-day outlook">
        <Kicker>The 5-day outlook</Kicker>
        <span className="wx-headline wx-headline--56">{firstSentence(overview)}</span>
      </section>
      <ol className="wx-days" data-testid="weather-day-grid">
        {cols.map((col, i) => (
          <li key={`${col.name}-${i}`} className={`wx-day${col.today ? " wx-day--today" : ""}`}>
            <span className="wx-day-name">{col.name}</span>
            <span className="wx-day-rain">{col.rain}</span>
            <div className="wx-day-plot">
              <span className="wx-day-high" style={{ top: col.highTop }}>
                {col.high}
              </span>
              <div className="wx-day-bar" style={{ top: col.barTop, height: col.barHeight }} />
              <span className="wx-day-low" style={{ top: col.lowTop }}>
                {col.low}
              </span>
            </div>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function AlmanacBoard({ board, today }: { board: Row; today?: Row }) {
  const moon = board.moon || {};
  const shadow = moonShadowOffset(moon.illumination, moon.age_days);
  const records = [
    {
      key: "high",
      name: "Record high",
      value: board.record_high ? degrees(board.record_high.value) : "—",
      note: board.record_high?.year ? String(board.record_high.year) : "No record yet",
    },
    {
      key: "low",
      name: "Record low",
      value: board.record_low ? degrees(board.record_low.value) : "—",
      note: board.record_low?.year ? String(board.record_low.year) : "No record yet",
    },
    {
      key: "today",
      name: "Today",
      value: degrees(today?.high),
      note: String(board.today_label || ""),
    },
  ];
  const date = almanacDate(today?.date);
  return (
    <div className="wx-board wx-board--almanac" data-testid="weather-board-almanac">
      <div className="wx-moon" aria-hidden="true" />
      <div
        className="wx-moon-shadow"
        aria-hidden="true"
        style={{ left: 1260 + shadow, top: 150 }}
      />
      <section className="wx-almanac" aria-label="Almanac">
        <Kicker>{date ? `The almanac · ${date}` : "The almanac"}</Kicker>
        <span className="wx-almanac-length">{dayLength(board.day_length_min)}</span>
        <span className="wx-almanac-note">
          of daylight today
          {dayLengthDelta(board.day_length_change_s)
            ? ` · ${dayLengthDelta(board.day_length_change_s)}`
            : ""}
        </span>
      </section>
      {moon.name ? (
        <section className="wx-moon-text" aria-label="Moon">
          <span className="wx-moon-name">{moon.name}</span>
          <span className="wx-moon-note">{nextMoon(moon.age_days)}</span>
        </section>
      ) : null}
      <section className="wx-records" aria-label="On this date">
        {records.map((r) => (
          <div key={r.key} className={`wx-record wx-record--${r.key}`}>
            <span className="wx-record-name">{r.name}</span>
            <span className="wx-record-value">{r.value}</span>
            <span className="wx-record-note">{r.note}</span>
          </div>
        ))}
      </section>
      {board.trivia ? <p className="wx-trivia">{board.trivia}</p> : null}
    </div>
  );
}

const SCOPE_NAMES: Record<string, string> = {
  local: "Local",
  national: "National",
  world: "World",
};

export function HeadlinesBoard({ scopes }: { scopes: Row[]; kind?: StageKind }) {
  const visible = scopes.filter((s) => s.available !== false && (s.items || []).length);
  return (
    <div className="wx-board wx-board--headlines" data-testid="weather-board-headlines">
      <section className="wx-headlines" aria-label="Headlines">
        <Kicker>The headlines</Kicker>
        <div className="wx-headline-cols">
          {visible.slice(0, 3).map((scope) => (
            <section
              key={scope.scope}
              className={`wx-headline-col wx-scope--${scope.scope}`}
              aria-label={`${scope.label} headlines`}
            >
              <span className="wx-scope-head">
                <span className="wx-scope-key" aria-hidden="true" />
                <span className="wx-scope-name">{SCOPE_NAMES[scope.scope] || scope.label}</span>
                <span className="wx-scope-place">{scope.label}</span>
              </span>
              <ol className="wx-headline-list">
                {(scope.items || []).slice(0, 4).map((item: Row, i: number) => (
                  <li key={`${i}-${item.title}`}>
                    <span className="wx-headline-title">{item.title}</span>
                    <span className="wx-headline-source">
                      {[item.source, item.age].filter(Boolean).join(" · ")}
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          ))}
        </div>
      </section>
    </div>
  );
}

export function RadarBoard({
  radar,
  cities,
  place,
  headline,
  elapsedMs,
  reducedMotion,
}: {
  radar: Row;
  cities: Row[];
  place: string;
  headline: string;
  elapsedMs: number;
  reducedMotion: boolean;
}) {
  const frames: Row[] = radar.frames || [];
  const index = mapFrameIndex(frames.length, elapsedMs, reducedMotion);
  const frame = frames[index] || {};
  const marker = radar.marker || { x: 0.5, y: 0.5 };
  const mx = Math.round(Number(marker.x) * 1920);
  const my = Math.round(Number(marker.y) * 1080);
  const progress = frames.length > 1 ? (index / (frames.length - 1)) * 100 : 100;
  return (
    <div className="wx-board wx-board--radar" data-testid="weather-board-radar">
      <figure
        className="wx-radar-map"
        data-testid="weather-radar"
        data-frame={index}
        data-animating={!reducedMotion && frames.length > 1 ? "true" : "false"}
      >
        {frames.map((f, i) => (
          <img
            key={f.url}
            src={f.url}
            alt={i === index ? `Radar at ${mapTimeLabel(f.time)}` : ""}
            aria-hidden={i === index ? undefined : true}
            className={`wx-radar-img${i === index ? " is-current" : ""}`}
            loading="eager"
          />
        ))}
        <figcaption className="wx-radar-source">
          {radar.source} · {mapTimeLabel(frame.time)}
        </figcaption>
      </figure>
      <div className="wx-radar-you" aria-hidden="true" style={{ left: mx - 13, top: my - 13 }} />
      <span className="wx-radar-place" style={{ left: mx + 27, top: my - 21 }}>
        {place}
      </span>
      <section className="wx-title wx-title--radar" aria-label="Radar">
        <Kicker>Radar · last 90 minutes</Kicker>
        {headline ? <span className="wx-headline wx-headline--radar">{headline}</span> : null}
      </section>
      {frames.length ? (
        <div className="wx-radar-loop">
          <span className="wx-radar-time">{mapTimeLabel(frames[0]?.time)}</span>
          <div className="wx-radar-track">
            <div className="wx-radar-fill" style={{ width: `${progress}%` }} />
          </div>
          <span className="wx-radar-time wx-radar-time--end">
            {mapTimeLabel(frames[frames.length - 1]?.time)}
          </span>
        </div>
      ) : null}
      <div className="wx-radar-legend" aria-label="Radar legend">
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
      </div>
      {cities.length ? (
        <aside className="wx-radar-obs" aria-label="Around the region">
          {cities.slice(0, 3).map((city) => (
            <span key={`${city.name}-${city.region}`}>
              {city.name} {degrees(city.temp)}
              {city.sky ? ` · ${String(city.sky).toLowerCase()}` : ""}
            </span>
          ))}
        </aside>
      ) : null}
    </div>
  );
}
