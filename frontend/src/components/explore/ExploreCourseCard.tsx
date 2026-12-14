import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { listCuratedLists, type CuratedList } from "../../api/client";
import { libraryShelvesDetailPath } from "../../lib/libraryTabs.js";
import { formatCourseProgress, pickCourseInProgress } from "../../lib/listsFormat";
import { libraryWatchTo } from "../../lib/theaterPlayer.js";

/** "Continue your course": shown only when the member has started a course. */
export default function ExploreCourseCard() {
  const location = useLocation();
  const [course, setCourse] = useState<CuratedList | null>(null);

  useEffect(() => {
    let cancelled = false;
    listCuratedLists()
      .then((res) => {
        const lists = Array.isArray((res as { items?: CuratedList[] })?.items)
          ? ((res as { items: CuratedList[] }).items)
          : [];
        if (!cancelled) setCourse(pickCourseInProgress(lists));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const next = course?.next_item;
  if (!course || !next?.rating_key) return null;
  const playTo = libraryWatchTo(String(next.rating_key), location);
  const resuming = next.watch_state === "in_progress" && Number(next.view_offset_ms || 0) > 0;
  const meta = [next.group_title, formatCourseProgress(course)].filter(Boolean).join(" · ");

  return (
    <section className="ex-section" aria-labelledby="ex-course-heading" data-testid="explore-course-card">
      <div className="ex-course-card">
        <div className="ex-course-card-art" aria-hidden="true">
          {next.poster_url ? <img src={next.poster_url} alt="" loading="lazy" /> : null}
        </div>
        <div>
          <p className="ex-course-card-eyebrow" id="ex-course-heading">
            Continue your course · {course.name}
          </p>
          <h2 className="ex-course-card-title">
            {next.title}
            {next.year ? ` (${next.year})` : ""}
          </h2>
          {meta ? <p className="ex-course-card-meta">{meta}</p> : null}
        </div>
        <div className="ex-course-card-actions">
          {playTo ? (
            <Link to={playTo} className="ls-btn ls-btn-primary" data-testid="explore-course-play">
              <span className="material-symbols-outlined" aria-hidden="true">
                play_arrow
              </span>
              {resuming ? "Resume" : "Play"}
            </Link>
          ) : null}
          <Link to={libraryShelvesDetailPath(course.id)} className="ls-btn" data-testid="explore-course-open">
            Open course
          </Link>
        </div>
      </div>
    </section>
  );
}
