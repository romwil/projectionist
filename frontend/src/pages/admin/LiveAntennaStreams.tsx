import { Fragment, useCallback, useEffect, useState } from "react";
import { getAntennaStreams, patchAntennaSettings, stopAntennaStream } from "../../api/client";
import StatusPill from "../../components/kit/StatusPill";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import {
  formatStreamUptime,
  streamViewersLabel,
  type AntennaStream,
} from "../../lib/liveAntennaAdmin";

const QUALITY_LABEL: Record<string, string> = { high: "High", medium: "Medium", low: "Low" };

type StreamsData = {
  streams?: AntennaStream[];
  encoders?: number;
  max_encoders?: number;
  profile?: string;
};

/**
 * Admin · Live · Antenna · Streams: who is watching what, at which qualities,
 * on which tuner, and the encoders that costs. Owner only (the route is
 * owner-only, and it names members). Refreshes every 5 s while open.
 */
export default function LiveAntennaStreams() {
  const [data, setData] = useState<StreamsData | null>(null);
  const [error, setError] = useState("");
  const [logFor, setLogFor] = useState("");
  const [saving, setSaving] = useState(false);
  const { confirm, modal } = useConfirmModal();

  const load = useCallback(async () => {
    try {
      setData((await getAntennaStreams()) as StreamsData);
      setError("");
    } catch {
      setError("Streams didn't load.");
    }
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(() => {
      if (typeof document === "undefined" || !document.hidden) load();
    }, 5_000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function stop(stream: AntennaStream) {
    const ok = await confirm({
      title: `Stop ${stream.display_number || stream.guide_number}?`,
      body: `Everyone watching it (${stream.viewers.length}) sees the stream end, and the tuner is freed.`,
      confirmLabel: "Stop stream",
      danger: true,
    });
    if (!ok) return;
    try {
      await stopAntennaStream(stream.id);
    } catch {
      setError("The stream didn't stop.");
    }
    load();
  }

  async function setProfile(profile: "balanced" | "full_motion") {
    setSaving(true);
    try {
      await patchAntennaSettings({ profile });
      await load();
    } catch {
      setError("The profile didn't save.");
    } finally {
      setSaving(false);
    }
  }

  const streams = data?.streams || [];
  const profile = data?.profile === "full_motion" ? "full_motion" : "balanced";
  return (
    <section className="lls-card ant-streams" data-testid="admin-antenna-streams">
      <div className="ant-streams-h">
        <h2 className="lls-ch">Streams</h2>
        <span className="lls-muted" data-testid="admin-antenna-encoders">
          {data ? `${data.encoders ?? 0} of ${data.max_encoders ?? "?"} encoders in use` : "Loading…"}
        </span>
        <span className="ant-seg" role="group" aria-label="Motion">
          {(
            [
              ["balanced", "Balanced", "30 frames a second. Right for news and most shows."],
              ["full_motion", "Full motion", "60 frames a second, for sports. About twice the CPU per stream."],
            ] as const
          ).map(([value, label, hint]) => (
            <button
              key={value}
              type="button"
              aria-pressed={profile === value}
              title={hint}
              disabled={saving}
              data-testid={`admin-antenna-profile-${value}`}
              onClick={() => profile !== value && setProfile(value)}
            >
              {label}
            </button>
          ))}
        </span>
      </div>
      <p className="lls-muted ant-pad">
        {profile === "full_motion"
          ? "Full motion: 60 frames a second, smoother for sports, about twice the CPU. New streams use it; streams already on keep theirs."
          : "Balanced: 30 frames a second. Switch to Full motion for sports; new streams use it."}
      </p>
      {error ? (
        <p className="ant-msg ant-msg--err" role="alert">
          {error}
        </p>
      ) : null}
      {streams.length === 0 ? (
        <p className="lls-muted ant-pad">Nobody is watching antenna TV right now.</p>
      ) : (
        <div className="ant-table-wrap">
          <table className="ant-table ant-streams-table">
            <thead>
              <tr>
                <th>#</th>
                <th>Channel</th>
                <th>Tuner</th>
                <th>Encoders</th>
                <th>Watching</th>
                <th>Up</th>
                <th>In</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {streams.map((stream) => (
                <Fragment key={stream.id}>
                  <tr data-testid="admin-antenna-stream">
                    <td>
                      <span className="ant-num">{stream.display_number || stream.guide_number}</span>
                    </td>
                    <td>{stream.channel_name || "—"}</td>
                    <td>
                      {stream.tuner_name || "—"}
                      {stream.failovers ? (
                        <>
                          {" "}
                          <StatusPill tone="warn">Moved {stream.failovers}×</StatusPill>
                        </>
                      ) : null}
                    </td>
                    <td>{stream.qualities.map((q) => QUALITY_LABEL[q] || q).join(" + ") || "—"}</td>
                    <td>{streamViewersLabel(stream.viewers, QUALITY_LABEL)}</td>
                    <td className="ant-dim">{formatStreamUptime(stream.uptime_s)}</td>
                    <td className="ant-dim">{stream.mbps_in != null ? `${stream.mbps_in} Mb/s` : "—"}</td>
                    <td className="ant-stream-actions">
                      <button
                        type="button"
                        className="kit-btn--ghost ant-sm"
                        aria-expanded={logFor === stream.id}
                        onClick={() => setLogFor(logFor === stream.id ? "" : stream.id)}
                      >
                        Log
                      </button>
                      <button
                        type="button"
                        className="kit-btn--ghost ant-sm"
                        data-testid="admin-antenna-stream-stop"
                        onClick={() => stop(stream)}
                      >
                        Stop
                      </button>
                    </td>
                  </tr>
                  {logFor === stream.id ? (
                    <tr className="ant-log-row">
                      <td colSpan={8}>
                        <pre className="ant-log" data-testid="admin-antenna-stream-log">
                          {(stream.log_tail || []).join("\n") || "ffmpeg hasn't logged anything for this stream."}
                        </pre>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {modal}
    </section>
  );
}
