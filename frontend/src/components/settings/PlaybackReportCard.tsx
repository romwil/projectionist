import { useEffect, useState } from "react";
import { getPlaybackReport } from "../../api/client";
import {
  reasonLabel,
  reportRows,
  type PlaybackReport,
} from "../../lib/playbackReport";

const DAYS = 7;

/** Owner-only "How playback is going": per-client health and the titles that fell back most. */
export default function PlaybackReportCard() {
  const [report, setReport] = useState<PlaybackReport | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let live = true;
    getPlaybackReport(DAYS)
      .then((payload) => {
        if (live) setReport(payload);
      })
      .catch(() => {
        if (live) setFailed(true);
      });
    return () => {
      live = false;
    };
  }, []);

  const rows = reportRows(report?.clients);
  const titles = report?.top_fallback_titles || [];

  return (
    <section className="olp-card" id="how-playback-is-going" data-testid="playback-report">
      <p className="olp-ch">How playback is going</p>
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-desc">Last {report?.days || DAYS} days, per device.</p>
        </div>
      </div>
      {failed ? (
        <p className="olp-note-line" data-testid="playback-report-error">
          Couldn’t load the playback report.
        </p>
      ) : !report ? (
        <p className="olp-note-line">Loading…</p>
      ) : rows.length === 0 ? (
        <p className="olp-note-line" data-testid="playback-report-empty">
          No plays recorded yet.
        </p>
      ) : (
        <>
          <div className="olp-tbl-wrap">
            <table className="olp-tbl" data-testid="playback-report-clients">
              <thead>
                <tr>
                  <th>Device</th>
                  <th>Plays</th>
                  <th>First picture (p50 / p95)</th>
                  <th>Disk wake-up (p95)</th>
                  <th>First video ready (p50)</th>
                  <th>Seek (p50)</th>
                  <th>Stalls per hour</th>
                  <th>Plex share</th>
                  <th>Wrong start</th>
                  <th>Pre-roll</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.key} data-testid={`playback-report-row-${row.key}`}>
                    <td>{row.name}</td>
                    <td>{row.plays}</td>
                    <td>{row.ttff}</td>
                    <td>{row.diskWait}</td>
                    <td>{row.firstSegment}</td>
                    <td>{row.seek}</td>
                    <td>{row.stalls}</td>
                    <td>{row.plex}</td>
                    <td>{row.wrongStart}</td>
                    <td data-testid={`playback-report-preroll-${row.key}`}>{row.preroll}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="olp-ch">Titles that fell back most</p>
          {titles.length === 0 ? (
            <p className="olp-note-line" data-testid="playback-report-no-fallbacks">
              No titles fell back.
            </p>
          ) : (
            <div className="olp-tbl-wrap">
              <table className="olp-tbl" data-testid="playback-report-fallbacks">
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Times</th>
                    <th>Usual reason</th>
                  </tr>
                </thead>
                <tbody>
                  {titles.map((item) => (
                    <tr key={item.rating_key}>
                      <td>{item.title}</td>
                      <td>{item.count}</td>
                      <td className="olp-tbl-muted">{reasonLabel(item.reason)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
