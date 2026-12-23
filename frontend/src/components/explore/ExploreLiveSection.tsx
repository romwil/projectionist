import { Link } from "react-router-dom";
import { liveWatchHref } from "../../lib/liveChannels.js";

export interface LiveChannelCard {
  id: string;
  name: string;
  nowTitle: string;
  percent: number | null;
  progressHint: string;
  thumbUrl?: string;
}

export interface ExploreLiveSectionProps {
  channels: LiveChannelCard[];
}

export default function ExploreLiveSection({ channels }: ExploreLiveSectionProps) {
  const visible = channels.slice(0, 4);
  if (!visible.length) return null;

  return (
    <section
      className="ex-section"
      aria-labelledby="ex-live-heading"
      data-testid="ex-section-live"
    >
      <div className="ex-rail-head">
        <div className="ex-rail-head-left">
          <h2 id="ex-live-heading" className="ex-rail-title ex-live-title">
            <span className="ex-live-dot" aria-hidden="true" />
            On Live now
          </h2>
        </div>
        <Link to="/live" className="ex-see-all" data-testid="ex-live-guide-link">
          Open the guide
        </Link>
      </div>

      <div className="ex-live-grid" role="list" aria-label="On Live now">
        {visible.map((ch, idx) => {
          const pct =
            ch.percent != null && Number.isFinite(ch.percent)
              ? Math.max(2, Math.min(100, Math.round(ch.percent)))
              : 0;
          return (
            <article
              key={ch.id || `${ch.name}-${idx}`}
              role="listitem"
              className={`ex-live-card${idx > 0 ? " ex-live-card-secondary" : ""}`}
              data-testid={`ex-live-card-${idx}`}
            >
              <Link to={liveWatchHref(ch.id)} className="ex-live-card-link">
                <div className="ex-live-thumb">
                  {ch.thumbUrl ? (
                    <img src={ch.thumbUrl} alt="" loading="lazy" decoding="async" />
                  ) : (
                    <span className="ex-live-thumb-fallback" aria-hidden="true">
                      LIVE
                    </span>
                  )}
                </div>
                <div className="ex-live-copy">
                  <p className="ex-live-channel">
                    <span className="ex-live-dot" aria-hidden="true" />
                    <span>{ch.name}</span>
                  </p>
                  <p className="ex-live-program">{ch.nowTitle || "On air"}</p>
                  {pct > 0 ? (
                    <div className="ex-live-bar" aria-hidden="true">
                      <span className="ex-live-bar-fill" style={{ width: `${pct}%` }} />
                    </div>
                  ) : null}
                  {ch.progressHint ? <p className="ex-live-meta">{ch.progressHint}</p> : null}
                </div>
              </Link>
            </article>
          );
        })}
      </div>
    </section>
  );
}
