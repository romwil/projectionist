import { useEffect, useState } from "react";
import { getStudioInsights, type StudioInsights } from "../../../api/liveStudio";
import { busiestHourLine, hourLabel, stayedLine } from "../../../lib/liveStudio";
import { useStudio } from "./studioContext";

/**
 * Look & health · Viewing (phase 4): who watches the channel, when, and where they
 * leave, from the last 30 days of tunes. Built from the Health card's parts (no board).
 */
export default function StudioViewing() {
  const { channel } = useStudio();
  const [data, setData] = useState<StudioInsights | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    getStudioInsights(channel.id)
      .then((next) => {
        if (live) {
          setData(next);
          setError(null);
        }
      })
      .catch((err) => {
        if (live) setError(err instanceof Error ? err.message : "Couldn’t load the viewing.");
      });
    return () => {
      live = false;
    };
  }, [channel.id]);

  const peak = Math.max(1, ...(data?.by_hour || []));

  return (
    <section className="lsl-card" aria-labelledby="lsl-viewing-h" data-testid="lsl-viewing">
      <div className="lsl-card-h">
        <h3 className="lst-h3" id="lsl-viewing-h">
          Viewing
        </h3>
        <span className="lst-mut lsl-checked">Last {data?.days ?? 30} days</span>
      </div>
      {error ? (
        <p className="lsl-empty lst-mut">{error}</p>
      ) : data == null ? (
        <p className="lsl-empty lst-mut">Counting who tuned in…</p>
      ) : !data.tunes || !Array.isArray(data.by_hour) ? (
        <p className="lsl-empty lst-mut" data-testid="lsl-viewing-empty">
          Nobody has tuned in to this channel in the last {data.days ?? 30} days.
        </p>
      ) : (
        <div className="lsl-viewing">
          <div className="lsl-vrow">
            <b>Who</b>
            <ul className="lsl-who" data-testid="lsl-who">
              {data.members.map((m) => (
                <li key={m.user_id}>
                  <span>{m.name}</span>
                  <span className="lst-mono lst-mut3">
                    {m.programmes} {m.programmes === 1 ? "programme" : "programmes"}
                  </span>
                </li>
              ))}
            </ul>
          </div>
          <div className="lsl-vrow">
            <b>When</b>
            <div>
              <div className="lsl-hours" data-testid="lsl-hours" aria-hidden="true">
                {data.by_hour.map((count, hour) => (
                  <span
                    key={hour}
                    className={count === peak && count > 0 ? "is-peak" : ""}
                    style={{ height: `${Math.max(4, Math.round((count / peak) * 100))}%` }}
                    title={`${hourLabel(hour)}: ${count}`}
                  />
                ))}
              </div>
              <div className="lsl-hours-axis lst-mono lst-mut3" aria-hidden="true">
                <span>12a</span>
                <span>6a</span>
                <span>12p</span>
                <span>6p</span>
                <span>12a</span>
              </div>
              <p className="lst-mut" data-testid="lsl-busiest">
                {busiestHourLine(data.by_hour)}
              </p>
            </div>
          </div>
          <div className="lsl-vrow">
            <b>Staying</b>
            <div data-testid="lsl-stayed">
              <p>{stayedLine(data.stayed)}</p>
              {data.leave_line ? <p className="lst-mut">{data.leave_line}</p> : null}
            </div>
          </div>
          {data.top.length ? (
            <div className="lsl-vrow">
              <b>Most watched</b>
              <ol className="lsl-who" data-testid="lsl-top">
                {data.top.map((t) => (
                  <li key={t.title}>
                    <span>{t.title}</span>
                    <span className="lst-mono lst-mut3">
                      {t.viewers} {t.viewers === 1 ? "viewer" : "viewers"}
                    </span>
                  </li>
                ))}
              </ol>
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
