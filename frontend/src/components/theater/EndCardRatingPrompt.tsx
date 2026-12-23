import { useEffect, useState } from "react";
import { saveReview } from "../../api/client";
import { movieEndCardHeading } from "../../lib/watchNew";
import Poster from "../Poster";
import { StarRatingPicker, formatStarsLabel } from "../ReviewPromptCard";

/**
 * UX-012/PRD-007 — ask for a rating right on the movie end card, not on
 * every pause. One tap persists via `saveReview`; an existing `user_stars`
 * pre-selects so re-rating the same movie doesn't start at zero.
 */
type EndCardRatingPromptProps = {
  detail?: {
    title?: string;
    year?: string | number | null;
    poster_url?: string | null;
    rating_key?: string | number | null;
    plex_rating_key?: string | number | null;
    tmdb_id?: string | number | null;
    tvdb_id?: string | number | null;
    user_stars?: number | null;
  } | null;
  onMoreLikeThis?: () => void;
  onBackToTitle?: () => void;
};

export default function EndCardRatingPrompt({
  detail,
  onMoreLikeThis,
  onBackToTitle,
}: EndCardRatingPromptProps) {
  const titleIdentity = String(
    detail?.rating_key || detail?.plex_rating_key || detail?.tmdb_id || "",
  );
  const [stars, setStars] = useState(
    Number(detail?.user_stars) > 0 ? Number(detail?.user_stars) : 0,
  );
  const [userEdited, setUserEdited] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [plexConflict, setPlexConflict] = useState<any | null>(null);
  const [savedStars, setSavedStars] = useState<number | null>(null);

  useEffect(() => {
    setStars(Number(detail?.user_stars) > 0 ? Number(detail?.user_stars) : 0);
    setUserEdited(false);
    setSavedStars(null);
    setError("");
    setPlexConflict(null);
    // Reset only when switching to a different movie so progressive enrichment
    // for the same title does not clear an in-progress selection or saved state.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [titleIdentity]);

  useEffect(() => {
    const incoming = Number(detail?.user_stars);
    if (!userEdited && savedStars == null && incoming > 0) {
      setStars(incoming);
    }
  }, [detail?.user_stars, userEdited, savedStars]);

  function handleSelectStars(next: number) {
    setUserEdited(true);
    setStars(next);
  }

  async function handleSave(replacePlexRating = false) {
    if (!stars || saving) return;
    setSaving(true);
    setError("");
    try {
      await saveReview({
        stars,
        title: detail?.title,
        media_type: "movie",
        rating_key: detail?.rating_key || detail?.plex_rating_key || null,
        tmdb_id: detail?.tmdb_id || null,
        tvdb_id: detail?.tvdb_id || null,
        prompted_by: "end_card",
        replace_plex_rating: replacePlexRating,
      });
      setPlexConflict(null);
      setSavedStars(stars);
    } catch (err: any) {
      if (err?.code === "plex_rating_conflict") {
        setPlexConflict(err.conflict);
        setSaving(false);
        return;
      }
      setError(err?.message || "Could not save rating");
    } finally {
      setSaving(false);
    }
  }

  const title = String(detail?.title || "").trim();
  const heading = movieEndCardHeading(title);
  const posterItemId = detail?.rating_key || detail?.plex_rating_key || detail?.tmdb_id || title;

  return (
    <aside
      className="pl-endcard"
      data-testid="library-end-card"
      data-theater-chrome="true"
      aria-labelledby="pl-end-card-heading"
    >
      <div className="pl-endcard-head">
        <div className="pl-endcard-poster" data-testid="pl-end-card-poster">
          <Poster
            src={detail?.poster_url}
            title={title || "Untitled"}
            year={detail?.year}
            itemId={posterItemId}
          />
        </div>
        <div className="pl-endcard-copy">
          <h2
            id="pl-end-card-heading"
            className="pl-endcard-title"
            data-testid="pl-end-card-title"
          >
            {heading}
          </h2>
          {detail?.year ? <p className="pl-endcard-meta">{detail.year}</p> : null}
        </div>
      </div>

      <div className="pl-endcard-rating" data-testid="library-end-card-rating">
        {savedStars ? (
          <p
            className="pl-endcard-saved"
            role="status"
            data-testid="library-end-card-rating-saved"
          >
            Saved {formatStarsLabel(savedStars)}★ for {title || "this title"}.
          </p>
        ) : (
          <>
            <div className="pl-endcard-rating-row">
              <StarRatingPicker
                value={stars}
                onChange={handleSelectStars}
                disabled={saving}
                label={`Rate ${title || "this title"}`}
                compact
              />
              {!plexConflict ? (
                <button
                  type="button"
                  className="pl-endcard-save"
                  data-testid="library-end-card-rate-save"
                  disabled={!stars || saving}
                  onClick={() => handleSave(false)}
                >
                  {saving ? "Saving…" : "Save rating"}
                </button>
              ) : null}
            </div>
            {plexConflict ? (
              <div className="pl-endcard-conflict" data-testid="review-plex-conflict">
                <p className="pl-endcard-conflict-copy">
                  Plex has {formatStarsLabel(plexConflict.plex_stars)}★ — keep or replace?
                </p>
                <div className="pl-endcard-conflict-actions">
                  <button
                    type="button"
                    className="td-btn-ghost"
                    disabled={saving}
                    onClick={() => setPlexConflict(null)}
                  >
                    Keep Plex rating
                  </button>
                  <button
                    type="button"
                    className="td-btn-primary"
                    disabled={saving}
                    onClick={() => handleSave(true)}
                  >
                    Replace on Plex
                  </button>
                </div>
              </div>
            ) : null}
            {error ? (
              <p
                className="pl-endcard-error"
                role="alert"
                data-testid="library-end-card-rating-error"
              >
                {error}
              </p>
            ) : null}
          </>
        )}
      </div>

      <div className="pl-endcard-actions">
        <button
          type="button"
          className="td-btn-primary"
          data-testid="pl-end-more-like-this"
          onClick={onMoreLikeThis}
        >
          More like this
        </button>
        <button
          type="button"
          className="td-btn-ghost"
          data-testid="pl-end-back-to-title"
          onClick={onBackToTitle}
        >
          Back to the title
        </button>
      </div>
    </aside>
  );
}
