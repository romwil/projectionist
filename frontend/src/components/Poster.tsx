import { useEffect, useRef, useState } from "react";
import { cachedPosterMark, loadedPosterMark, posterIsShown, posterSrcSet } from "../lib/posterShown";

type PosterProps = {
  src?: string | null;
  title?: string | null;
  year?: string | number | null;
  itemId?: string | number | null;
  className?: string;
  /** Draw the title on the art. Shelves that put the title under the card leave this off. */
  titleOnArt?: boolean;
};

/**
 * Shelf and lockup art: a 1px hairline rim, Brand v2 loading sheen while
 * decoding, and a designed Surface 2 fallback (stacked-reels mark + display
 * title) whenever art is missing or fails to load.
 */
export default function Poster({
  src,
  title,
  year,
  itemId: _itemId,
  className,
  titleOnArt = false,
}: PosterProps) {
  const label = String(title || "").trim() || "Untitled";
  const [loadedSrc, setLoadedSrc] = useState("");
  const [failedSrc, setFailedSrc] = useState("");
  const art = String(src || "").trim();
  const failed = Boolean(art && failedSrc === art);
  const shown = !failed && posterIsShown(art, loadedSrc);
  const isLoading = Boolean(art && !shown && !failed);
  const imgRef = useRef<HTMLImageElement>(null);

  useEffect(() => {
    const mark = cachedPosterMark(art, imgRef.current);
    if (mark) setLoadedSrc(mark);
  }, [art]);

  return (
    <div
      className={`poster poster-fallback${isLoading ? " is-loading" : ""}${className ? ` ${className}` : ""}`}
      data-testid={art && !failed ? "poster" : "poster-missing-art"}
      role="img"
      aria-label={year ? `${label}, ${year}` : label}
      title={label}
    >
      <div className="poster-placeholder" aria-hidden={art && !failed ? true : undefined}>
        {isLoading ? <span className="poster-sheen" aria-hidden="true" /> : null}
        {!art || failed || !shown ? (
          <span className="poster-lockup">
            <svg
              className="poster-reels-mark"
              viewBox="0 0 28 32"
              width="18"
              height="20"
              fill="none"
              aria-hidden="true"
            >
              <g stroke="currentColor" strokeWidth="1.6">
                <circle cx="14" cy="9" r="6" />
                <circle cx="14" cy="9" r="1.8" fill="currentColor" stroke="none" />
                <circle cx="14" cy="23" r="6" />
                <circle cx="14" cy="23" r="1.8" fill="currentColor" stroke="none" />
              </g>
            </svg>
            <span className="poster-lockup-meta">
              <span className="poster-fallback-title poster-lockup-title">{label}</span>
              {year ? <span className="poster-fallback-year poster-lockup-year">{year}</span> : null}
            </span>
          </span>
        ) : null}
      </div>
      {art && !failed ? (
        <img
          ref={imgRef}
          key={art}
          src={art}
          srcSet={posterSrcSet(art) || undefined}
          sizes="(max-width: 600px) 33vw, 185px"
          alt=""
          aria-hidden="true"
          className={`poster-art${shown ? " is-shown" : ""}`}
          loading="lazy"
          onLoad={() => setLoadedSrc(loadedPosterMark(art))}
          onError={() => {
            setLoadedSrc("");
            setFailedSrc(art);
          }}
        />
      ) : null}
      {titleOnArt ? <span className="poster-scrim" aria-hidden="true" /> : null}
    </div>
  );
}
