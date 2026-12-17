import { useEffect, useState } from "react";
import { previewStudioChannel, type StudioAiring } from "../../../api/liveStudio";
import { clock, previewMoments, runtimeLabel, sourceColourVar } from "../../../lib/liveStudio";
import { useStudio } from "./studioContext";

const DEBOUNCE_MS = 400;
const HOURS = 168;

function meta(airing: StudioAiring): string {
  const ends = `ends ${clock(airing.ends_at_ms)}`;
  const length = runtimeLabel(airing.ends_at_ms - airing.starts_at_ms);
  if (airing.show_title) {
    const se =
      airing.season != null && airing.episode != null ? `S${airing.season} E${airing.episode}` : "";
    return [se, airing.title, length].filter(Boolean).join(" · ");
  }
  return [airing.year, length, ends].filter(Boolean).join(" · ");
}

/**
 * The live preview beside every Studio tab: On now · Tonight at 8 · Saturday morning. It asks
 * the server's `preview` (nothing is written), with the tab's unsaved edits when there are any.
 * On a phone it collapses to a dock; tap to expand the three moments.
 */
export default function StudioPreview() {
  const { channel, draft } = useStudio();
  const [airings, setAirings] = useState<StudioAiring[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      previewStudioChannel(channel.id, { ...(draft || {}), hours: HOURS }, controller.signal)
        .then((result) => {
          setAirings(result.airings || []);
          setNow(Date.now());
          setFailed(false);
        })
        .catch((err) => {
          if ((err as { name?: string })?.name === "AbortError") return;
          setFailed(true);
        });
    }, DEBOUNCE_MS);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [channel, draft]);

  const moments = previewMoments(airings || [], now);
  const sourceIndex = new Map(channel.sources.map((s, i) => [s.id, i]));
  const sourceLabel = new Map(channel.sources.map((s) => [s.id, s.label]));
  const first = moments[0]?.airing;
  const second = moments[1];

  return (
    <aside
      className={`lst-preview${open ? " is-open" : ""}`}
      aria-label="Preview"
      data-testid="lst-preview"
      data-draft={draft ? "true" : "false"}
    >
      <button
        type="button"
        className="lst-dock"
        aria-expanded={open}
        data-testid="lst-dock"
        onClick={() => setOpen((v) => !v)}
      >
        <span className="lst-dock-copy">
          <span className="lst-dock-now">
            <span className="lst-live">NOW</span>{" "}
            {first ? first.show_title || first.title : "Nothing on"}
          </span>
          <span className="lst-dock-next">
            {second?.label}
            {second?.airing ? ` · ${second.airing.show_title || second.airing.title}` : ""}
          </span>
        </span>
        <span className="material-symbols-outlined" aria-hidden="true">
          {open ? "expand_more" : "expand_less"}
        </span>
      </button>
      <div className="lst-preview-in">
        <div className="lst-preview-h">
          <span className="lst-eyebrow">Preview</span>
          {draft ? (
            <span className="kit-pill kit-pill--warn" data-testid="lst-preview-draft">
              Draft
            </span>
          ) : (
            <span className="lst-mut3">Updates as you edit</span>
          )}
        </div>
        {failed ? (
          <p className="lst-mut">The preview couldn’t load. It will try again on the next edit.</p>
        ) : null}
        {airings == null && !failed ? <p className="lst-mut">Working out what airs…</p> : null}
        {airings != null
          ? moments.map((moment) => {
              const a = moment.airing;
              const index = a?.source_id != null ? sourceIndex.get(a.source_id) : undefined;
              return (
                <div
                  className="lst-moment"
                  key={moment.key}
                  data-testid={`lst-moment-${moment.key}`}
                >
                  <div className="lst-moment-when">
                    <span>{moment.label}</span>
                    {moment.key === "now" && a && channel.enabled ? (
                      <span className="lst-live-tag">
                        <i aria-hidden="true" />
                        LIVE
                      </span>
                    ) : null}
                  </div>
                  {moment.key === "now" ? <div className="lst-thumb" aria-hidden="true" /> : null}
                  {a ? (
                    <>
                      <div className="lst-moment-t">{a.show_title || a.title || "Untitled"}</div>
                      <div className="lst-moment-m">{meta(a)}</div>
                      {a.source_id ? (
                        <div className="lst-moment-m lst-moment-src">
                          <span
                            className="lst-dot"
                            style={{
                              background:
                                index != null ? sourceColourVar(index) : "var(--pj-text3)",
                            }}
                          />
                          {a.kind === "special"
                            ? "Special"
                            : sourceLabel.get(a.source_id) || "Pool"}
                        </div>
                      ) : null}
                      {a.why ? <div className="lst-why">{a.why}</div> : null}
                    </>
                  ) : (
                    <div className="lst-mut">Nothing scheduled.</div>
                  )}
                </div>
              );
            })
          : null}
      </div>
    </aside>
  );
}
