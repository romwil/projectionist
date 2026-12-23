import type { ReactNode } from "react";
import { mapTimeLabel } from "../../../lib/weatherChannel";
import {
  alertKind,
  alertsHeadline,
  alertSummary,
  dayLength,
  dayParts,
  daylightBars,
  daylightMinutes,
  daylightStory,
  degrees,
  firstSentence,
  regionalChips,
  regionalFacts,
  webcamAge,
  type SkyIcon,
} from "../../../lib/weatherStage";

/**
 * The six later TV segments, built to design/boards/weather/tv-overview,
 * tv-alerts, tv-regional, tv-satellite, tv-webcams and tv-seasonal (added
 * 2026-12-04). Same 1920×1080 stage, header and chyron as the other boards.
 */

type Row = Record<string, any>;

function Title({ kicker, headline }: { kicker: string; headline?: string }) {
  return (
    <section className="wx-title" aria-label={kicker}>
      <span className="wx-kicker">{kicker}</span>
      {headline ? <span className="wx-headline wx-headline--60">{headline}</span> : null}
    </section>
  );
}

/** The boards' small sky pictures: sun, sun behind cloud, cloud, rain/snow cloud, moon. */
export function SkyPicture({ icon, size = "card" }: { icon: SkyIcon; size?: "card" | "chip" }) {
  const sun = icon === "sun" || icon === "partly";
  const cloud = icon === "partly" || icon === "cloud" || icon === "rain" || icon === "snow";
  return (
    <span className={`wx-sky wx-sky--${size} wx-sky--${icon}`} aria-hidden="true" data-icon={icon}>
      {sun ? <span className="wx-sky-sun" /> : null}
      {icon === "moon" ? <span className="wx-sky-moon" /> : null}
      {cloud ? (
        <>
          <span className="wx-sky-cloud" />
          {size === "card" ? <span className="wx-sky-puff" /> : null}
        </>
      ) : null}
    </span>
  );
}

/* -------------------------------------------------------------- The day ahead */

export function OverviewBoard({
  hours,
  days,
  current,
  air,
  text,
}: {
  hours: Row[];
  days: Row[];
  current?: Row | null;
  air?: Row | null;
  text?: string;
}) {
  const parts = dayParts(hours, days);
  const facts: Array<{ key: string; label: string; note: string }> = [];
  if (air?.uv_index != null)
    facts.push({ key: "uv", label: `UV ${air.uv_index}`, note: String(air.uv_label || "") });
  if (air?.aqi != null)
    facts.push({ key: "aqi", label: `Air quality ${air.aqi}`, note: String(air.aqi_label || "") });
  if (current?.wind != null) {
    const gusts = Number(current.gusts);
    const wind = `${current.wind_dir || ""} ${Math.round(Number(current.wind))}`.trim();
    facts.push({
      key: "wind",
      label: "Wind",
      note:
        Number.isFinite(gusts) && gusts > Number(current.wind)
          ? `${wind}, gusts to ${Math.round(gusts)}`
          : wind,
    });
  }
  return (
    <div className="wx-board wx-board--overview" data-testid="weather-board-overview">
      <Title kicker="The day ahead" headline={firstSentence(text)} />
      {parts.map((part, i) => (
        <div
          key={part.key}
          className="wx-card wx-part"
          style={{ left: 80 + i * 600 }}
          data-testid="weather-overview-part"
        >
          <span className="wx-card-name">{part.name}</span>
          <span className="wx-part-art">
            <SkyPicture icon={part.icon} />
          </span>
          <span className="wx-part-temp">{degrees(part.temp)}</span>
          <span className="wx-part-sky">{part.sky}</span>
          <span className="wx-part-rain">{Math.round(part.precip)}% rain</span>
        </div>
      ))}
      {facts.length ? (
        <p className="wx-facts">
          {facts.map((f) => (
            <span key={f.key}>
              <b>{f.label}</b>
              {f.note ? ` · ${f.note}` : ""}
            </span>
          ))}
        </p>
      ) : null}
    </div>
  );
}

/* -------------------------------------------------------------- Weather alerts */

const KIND_LABEL: Record<string, string> = {
  warning: "Warning",
  watch: "Watch",
  advisory: "Advisory",
  statement: "Statement",
  alert: "Alert",
};

function untilLine(alert: Row) {
  const parts = [];
  if (alert.ends_label) parts.push(`Until ${alert.ends_label}`);
  if (alert.area_short) parts.push(alert.area_short);
  return parts.join(" · ");
}

export function bulletinText(alert: Row): string {
  const area = alert.area_short ? ` for ${alert.area_short}` : "";
  const until = alert.ends_label ? ` until ${alert.ends_label}` : "";
  return `${alert.event}${area}${until}`;
}

/** What is happening, then what to do: the hazard's first sentence and the instruction's. */
function leadText(alert: Row): string {
  const what = alertSummary(alert, alert.instruction ? 1 : 2);
  const todo = alert.instruction ? alertSummary({ description: alert.instruction }, 1) : "";
  return [what, todo].filter(Boolean).join(" ");
}

export function AlertsBoard({ items }: { items: Row[] }) {
  const [lead, ...rest] = items;
  const warning = items.find((item) => alertKind(item) === "warning");
  if (!lead) return null;
  const leadKind = alertKind(lead);
  return (
    <div className="wx-board wx-board--alerts" data-testid="weather-board-alerts">
      <Title kicker="Weather alerts" headline={alertsHeadline(items)} />
      <article className={`wx-alert-lead wx-alert--${leadKind}`} data-testid="weather-alert-lead">
        <span className="wx-alert-meta">
          <span className={`wx-alert-chip wx-alert-chip--${leadKind}`}>{KIND_LABEL[leadKind]}</span>
          <span>{untilLine(lead)}</span>
        </span>
        <span className="wx-alert-title">{lead.event}</span>
        <p className="wx-alert-text">{leadText(lead)}</p>
        {lead.sender ? (
          <span className="wx-alert-issued">
            Issued by {lead.sender}
            {lead.onset_label ? ` · ${lead.onset_label}` : ""}
          </span>
        ) : null}
      </article>
      {rest.slice(0, 2).map((alert, i) => {
        const kind = alertKind(alert);
        return (
          <article
            key={alert.id || `${alert.event}-${i}`}
            className="wx-card wx-alert-side"
            style={{ top: 320 + i * 235 }}
            data-testid="weather-alert-side"
          >
            <span className="wx-alert-meta wx-alert-meta--side">
              <span className={`wx-alert-chip wx-alert-chip--small wx-alert-chip--${kind}`}>
                {KIND_LABEL[kind]}
              </span>
              {alert.ends_label ? <span>Until {alert.ends_label}</span> : null}
            </span>
            <span className="wx-alert-side-title">{alert.event}</span>
            <span className="wx-alert-side-text">{alertSummary(alert, 1)}</span>
          </article>
        );
      })}
      {warning ? (
        <p className="wx-bulletin wx-bulletin--board" data-testid="weather-bulletin-bar">
          <span className="wx-bulletin-kicker">Weather bulletin</span>
          <span>{bulletinText(warning)}</span>
        </p>
      ) : null}
    </div>
  );
}

/* ---------------------------------------------------------- Around the region */

const REGION_PATH =
  "M150 420 C 300 330, 520 360, 700 330 S 1080 300, 1240 380 S 1500 520, 1460 700 S 1180 860, 900 840 S 420 880, 260 780 S 60 560, 150 420 Z";

export function RegionalBoard({
  cities,
  latitude,
  longitude,
  place,
  current,
  headline,
}: {
  cities: Row[];
  latitude: unknown;
  longitude: unknown;
  place: string;
  current?: Row | null;
  headline?: string;
}) {
  const chips = regionalChips(cities, {
    latitude,
    longitude,
    name: place,
    temp: current?.temp,
    code: current?.code,
    night: current?.is_day === false,
  });
  const facts = regionalFacts(chips);
  const wet = facts.wettest !== "Dry everywhere";
  return (
    <div className="wx-board wx-board--regional" data-testid="weather-board-regional">
      <svg className="wx-region-map" viewBox="0 0 1920 1080" aria-hidden="true">
        <path d={REGION_PATH} className="wx-region-land" />
        {wet ? (
          <path d="M1240 380 C 1320 430, 1380 520, 1460 700" className="wx-region-front" />
        ) : null}
      </svg>
      <Title kicker="Around the region" headline={headline} />
      {chips.map((chip) => (
        <span
          key={`${chip.name}-${chip.home ? "home" : "city"}`}
          className={`wx-region-chip${chip.home ? " is-home" : ""}`}
          style={{ left: chip.x, top: chip.y }}
          data-testid="weather-region-chip"
        >
          <SkyPicture icon={chip.icon} size="chip" />
          <b>{degrees(chip.temp)}</b>
          <span>{chip.name}</span>
        </span>
      ))}
      <aside className="wx-card wx-region-facts" aria-label="Around the region">
        <span className="wx-card-name">Warmest</span>
        <span className="wx-region-fact">{facts.warmest}</span>
        <span className="wx-card-name">Coldest</span>
        <span className="wx-region-fact">{facts.coldest}</span>
        <span className="wx-card-name">Wettest</span>
        <span className="wx-region-fact wx-region-fact--last">{facts.wettest}</span>
      </aside>
    </div>
  );
}

/* ----------------------------------------------------------------- From space */

export function SatelliteBoard({ satellite, headline }: { satellite: Row; headline?: string }) {
  const time = mapTimeLabel(satellite.time);
  return (
    <div className="wx-board wx-board--satellite" data-testid="weather-board-satellite">
      <Title kicker="From space" headline={headline} />
      <figure className="wx-satellite">
        <img src={satellite.url} alt={time ? `Satellite at ${time}` : "Satellite"} />
        <figcaption className="wx-satellite-source">
          {[satellite.source, time].filter(Boolean).join(" · ")}
        </figcaption>
      </figure>
    </div>
  );
}

/* --------------------------------------------------------------- Look outside */

export function WebcamsBoard({
  cams,
  headline,
  now,
}: {
  cams: Row[];
  headline?: string;
  now: Date;
}) {
  const shown = cams.slice(0, 4);
  return (
    <div className="wx-board wx-board--webcams" data-testid="weather-board-webcams">
      <Title kicker="Look outside" headline={headline} />
      {shown.map((cam, i) => {
        const age = webcamAge(cam.time, now);
        return (
          <figure
            key={cam.url}
            className="wx-cam"
            style={{ left: i % 2 ? 970 : 80, top: i < 2 ? 300 : 585 }}
            data-testid="weather-webcam"
          >
            <img src={cam.url} alt={cam.title || "Webcam"} />
            <span className="wx-cam-shade" aria-hidden="true" />
            <figcaption className="wx-cam-name">{cam.title || cam.city}</figcaption>
            {age.label ? (
              <span className="wx-cam-age">
                {age.live ? <span className="wx-cam-dot" aria-hidden="true" /> : null}
                {age.label}
              </span>
            ) : null}
          </figure>
        );
      })}
    </div>
  );
}

/* ----------------------------------------------------------------- The season */

function daylightLabel(minutes: number): string {
  const m = Math.round(minutes);
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

function SeasonFact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <span className="wx-card-name">{name}</span>
      <span className="wx-season-value">{children}</span>
    </>
  );
}

export function SeasonalBoard({
  latitude,
  seasonal,
  almanac,
  today,
}: {
  latitude: unknown;
  seasonal: Row;
  almanac?: Row | null;
  today: Date;
}) {
  const lat = Number(latitude);
  const hasLat = latitude != null && latitude !== "" && Number.isFinite(lat);
  const bars = hasLat ? daylightBars(lat, today) : [];
  const story = hasLat ? daylightStory(lat, today) : null;
  const minutes =
    almanac?.day_length_min ?? (hasLat ? Math.round(daylightMinutes(lat, today)) : null);
  const frost = seasonal.frost || null;
  const springSide = today.getMonth() < 6 !== lat < 0;
  const tie = (seasonal.holidays || [])[0];
  const season = seasonal.next_season || {};
  return (
    <div className="wx-board wx-board--seasonal" data-testid="weather-board-seasonal">
      <Title kicker="The season" headline={story?.headline} />
      {bars.length ? (
        <figure className="wx-daylight" aria-label="Hours of daylight, week by week">
          <span className="wx-card-name wx-daylight-name">Hours of daylight, week by week</span>
          {bars.map((bar, i) => (
            <span key={i} className="wx-daylight-col" style={{ left: 120 + i * 78 }}>
              <span
                className={`wx-daylight-bar${bar.turn ? " is-turn" : ""}`}
                style={{ height: bar.height }}
                data-testid="weather-daylight-bar"
                title={dayLength(bar.minutes)}
              />
              {bar.label ? <span className="wx-daylight-label">{bar.label}</span> : null}
            </span>
          ))}
        </figure>
      ) : null}
      <aside className="wx-card wx-season-card" aria-label="The season">
        {minutes != null ? (
          <>
            <span className="wx-card-name">Daylight</span>
            <span className="wx-season-big">{daylightLabel(minutes)} today</span>
            {story ? <span className="wx-season-note">{story.note}</span> : null}
          </>
        ) : null}
        {frost ? (
          <SeasonFact name={springSide ? "Last frost" : "First frost"}>
            Average: {springSide ? frost.last_spring : frost.first_fall}
          </SeasonFact>
        ) : null}
        {tie ? (
          <SeasonFact name={tie.name}>
            {tie.kind === "forecast"
              ? `${tie.weekday_name}: ${tie.sky}, ${degrees(tie.high)} / ${degrees(tie.low)}`
              : `First snow most years by ${tie.first_snow_by}`}
          </SeasonFact>
        ) : season.name ? (
          <SeasonFact name="Next season">
            {season.days} days to the {season.name}
          </SeasonFact>
        ) : null}
      </aside>
    </div>
  );
}
