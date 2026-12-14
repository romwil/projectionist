import PosterArt from "../PosterArt";
import TitleDetailLink from "../TitleDetailLink";
import { libraryProgressFraction } from "../../lib/libraryBrowseNew";
import { watchProgressState } from "../../lib/watchProgress.js";

type Props = { item: any };

/**
 * One Library grid cell: the shipped Poster (depth treatment, lift on hover and
 * focus), a check badge when watched, a progress bar when partly watched,
 * then title and year.
 */
export default function LibraryPosterCard({ item }: Props) {
  const state = watchProgressState(item);
  const fraction = state === "partial" ? libraryProgressFraction(item) : null;
  const linkItem = {
    ...item,
    in_library: item?.in_library ?? Boolean(item?.rating_key || item?.plex_rating_key),
  };
  const body = (
    <>
      <span className="lib-card-art">
        <PosterArt
          posterUrl={item.poster_url}
          title={item.title}
          year={item.year}
          itemId={item.id || item.rating_key || item.plex_rating_key}
        />
        {state === "watched" ? (
          <span className="lib-card-check" role="img" aria-label="Watched" data-testid="library-card-watched">
            <span className="material-symbols-outlined" aria-hidden="true">
              check
            </span>
          </span>
        ) : null}
        {fraction != null ? (
          <span
            className="lib-card-progress"
            role="img"
            aria-label="In progress"
            data-testid="library-card-progress"
          >
            <span style={{ width: `${Math.round(fraction * 100)}%` }} />
          </span>
        ) : null}
      </span>
      <span className="lib-card-title">
        {item.title || "Untitled"}
      </span>
      {item.year ? <span className="lib-card-year">{item.year}</span> : null}
    </>
  );
  return (
    <li className="lib-card" data-testid="library-card">
      <TitleDetailLink item={linkItem} className="lib-card-link">
        {body}
      </TitleDetailLink>
    </li>
  );
}
