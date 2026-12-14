import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { formatApiError } from "../../lib/apiError";
import {
  bufferAheadSec,
  describeAudioStream,
  describeVideoStream,
  formatBitrate,
  formatBytes,
  type MediaDetails,
} from "../../lib/mediaInfo";

function Icon({ name }: { name: string }) {
  return (
    <span className="material-symbols-outlined" aria-hidden="true">
      {name}
    </span>
  );
}

type LiveStats = {
  delivery: string;
  reason: string;
  quality: string;
  bandwidthBps: number;
  bufferSec: number;
  droppedFrames: number;
  totalFrames: number;
  width: number;
  height: number;
};

type Props = {
  ratingKey: string;
  /** Delivery path as the player knows it: direct, remux or transcode. */
  delivery: string;
  /** Engine planner or fallback reason, if any. */
  reason?: string;
  /** Current quality label ("Original", "720p · 4 Mbps"…). */
  qualityLabel?: string;
  /** Engine or Plex, for the path line. */
  engine?: boolean;
  getVideo: () => HTMLVideoElement | null;
  getHls: () => { bandwidthEstimate?: number } | null;
  onClose: () => void;
};

function readStats(props: Props): LiveStats {
  const video = props.getVideo();
  const quality =
    video && typeof video.getVideoPlaybackQuality === "function"
      ? video.getVideoPlaybackQuality()
      : null;
  return {
    delivery: props.delivery,
    reason: props.reason || "",
    quality: props.qualityLabel || "Original",
    bandwidthBps: Number(props.getHls()?.bandwidthEstimate) || 0,
    bufferSec: video ? bufferAheadSec(video) : 0,
    droppedFrames: quality?.droppedVideoFrames ?? 0,
    totalFrames: quality?.totalVideoFrames ?? 0,
    width: video?.videoWidth ?? 0,
    height: video?.videoHeight ?? 0,
  };
}

function Row({ label, value }: { label: string; value: string | number | null | undefined }) {
  if (value === null || value === undefined || value === "" || value === 0) return null;
  return (
    <div className="pl-info-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

/**
 * Owner-only technical details for what's playing: the file, every stream, and
 * what this playback is doing right now (Plex shows the first two; the third is ours).
 */
export default function MediaInfoPanel(props: Props) {
  const { ratingKey, onClose } = props;
  const [details, setDetails] = useState<MediaDetails | null>(null);
  const [error, setError] = useState("");
  const [stats, setStats] = useState<LiveStats>(() => readStats(props));

  useEffect(() => {
    let cancelled = false;
    api<MediaDetails>(`/playback/media/${encodeURIComponent(ratingKey)}/details`)
      .then((body) => {
        if (!cancelled) setDetails(body);
      })
      .catch((err) => {
        if (!cancelled) setError(formatApiError(err));
      });
    return () => {
      cancelled = true;
    };
  }, [ratingKey]);

  useEffect(() => {
    const id = window.setInterval(() => setStats(readStats(props)), 1000);
    return () => window.clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.delivery, props.reason, props.qualityLabel, props.engine]);

  const streams = details?.streams || [];
  const video = streams.filter((s) => s.codec_type === "video");
  const audio = streams.filter((s) => s.codec_type === "audio");
  const subs = streams.filter((s) => s.codec_type === "subtitle");
  const path = `${stats.delivery || "—"} · ${props.engine ? "Projectionist engine" : "Plex"}`;

  return (
    <section
      className="pl-panel pl-info-panel"
      aria-label="Media info"
      data-theater-chrome="true"
      data-testid="pl-media-info"
    >
      <header className="pl-panel-head">
        <h3>Media info</h3>
        <button
          type="button"
          className="pl-icon-btn"
          onClick={onClose}
          aria-label="Close"
          data-testid="pl-media-info-close"
        >
          <Icon name="close" />
        </button>
      </header>

      <p className="pl-panel-label">Now playing</p>
      <dl className="pl-info-list" data-testid="pl-media-info-live">
        <Row label="Path" value={path} />
        <Row label="Why" value={stats.reason} />
        <Row label="Quality" value={stats.quality} />
        <Row
          label="Picture"
          value={stats.width && stats.height ? `${stats.width}×${stats.height}` : ""}
        />
        <Row label="Network" value={stats.bandwidthBps ? formatBitrate(stats.bandwidthBps) : ""} />
        <Row label="Buffer ahead" value={`${stats.bufferSec.toFixed(1)} s`} />
        <Row
          label="Dropped frames"
          value={
            stats.totalFrames ? `${stats.droppedFrames} of ${stats.totalFrames.toLocaleString()}` : ""
          }
        />
      </dl>

      {error ? (
        <p className="pl-quality-error" role="alert">
          {error}
        </p>
      ) : null}
      {!details && !error ? <p className="pl-panel-label">Reading the file…</p> : null}

      {details ? (
        <>
          <p className="pl-panel-label">File</p>
          <dl className="pl-info-list" data-testid="pl-media-info-file">
            <Row label="Name" value={details.file?.name} />
            <Row label="Folder" value={details.file?.path ? details.file.path.replace(/[^/\\]*$/, "") : ""} />
            <Row label="Size" value={formatBytes(details.file?.size_bytes || 0)} />
            <Row label="Container" value={details.container?.toUpperCase()} />
            <Row label="Bitrate" value={formatBitrate(details.file?.bitrate_bps || 0)} />
          </dl>

          {video.map((stream) => (
            <div key={`v${stream.index}`}>
              <p className="pl-panel-label">Video</p>
              <dl className="pl-info-list">
                {describeVideoStream(stream).map(([label, value]) => (
                  <Row key={label} label={label} value={value} />
                ))}
              </dl>
            </div>
          ))}

          {audio.length ? <p className="pl-panel-label">Audio</p> : null}
          {audio.map((stream) => (
            <dl className="pl-info-list" key={`a${stream.index}`}>
              {describeAudioStream(stream).map(([label, value]) => (
                <Row key={label} label={label} value={value} />
              ))}
            </dl>
          ))}

          {subs.length ? (
            <>
              <p className="pl-panel-label">Subtitles in the file</p>
              <ul className="pl-info-subs">
                {subs.map((stream) => (
                  <li key={`s${stream.index}`}>
                    {[
                      stream.language ? stream.language.toUpperCase() : "Unknown language",
                      stream.codec.toUpperCase(),
                      stream.subtitle_kind === "image" ? "image" : "text",
                      stream.title,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
