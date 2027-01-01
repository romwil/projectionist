import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent, MouseEvent, ReactNode } from "react";

import { getLibraryEpisode } from "../../api/client";
import { useTitleDetail } from "../../hooks/useTitleDetail.js";
import { filmInfo, episodeInfo, type TitleInfo, type TitleInfoPerson } from "../../lib/titleInfo";
import { followLateFacts } from "../../lib/lateFacts";

function Icon({ name }: { name: string }) {
  return (
    <span className="material-symbols-outlined" aria-hidden="true">
      {name}
    </span>
  );
}

function Person({ person }: { person: TitleInfoPerson }) {
  const [broken, setBroken] = useState(false);
  return (
    <li className="pl-title-person">
      <span className="pl-title-face" aria-hidden="true">
        {person.photo && !broken ? (
          <img
            src={person.photo}
            alt=""
            loading="lazy"
            decoding="async"
            onError={() => setBroken(true)}
          />
        ) : (
          person.initials
        )}
      </span>
      <span className="pl-title-person-text">
        <span>{person.name}</span>
        {person.role ? <span className="pl-title-role">{person.role}</span> : null}
      </span>
    </li>
  );
}

type Props = {
  ratingKey: string;
  episode: boolean;
  /** The title's own page. Opening it leaves the player. */
  href: string;
  onOpenPage: (href: string) => void;
  onClose: () => void;
};

type FrameProps = Omit<Props, "ratingKey" | "episode"> & {
  info: TitleInfo | null;
  error: string;
};

function Frame({ info, error, href, onOpenPage, onClose }: FrameProps) {
  const panelRef = useRef<HTMLElement | null>(null);

  // The menu item that opened this is gone, and the player hears keys only from inside itself.
  useEffect(() => {
    const player = panelRef.current?.closest<HTMLElement>("[data-testid='library-player']");
    panelRef.current?.focus({ preventScroll: true });
    return () => player?.focus({ preventScroll: true });
  }, []);

  /** Up and down scroll the details here; elsewhere in the player they have other jobs. */
  function keepScrollKeys(event: KeyboardEvent) {
    if (event.key === "ArrowUp" || event.key === "ArrowDown") event.stopPropagation();
  }

  function openPage(event: MouseEvent<HTMLAnchorElement>) {
    // A new tab or window leaves the film playing here.
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onOpenPage(href);
  }

  let body: ReactNode;
  if (info) {
    body = (
      <>
        <div className="pl-title-col pl-title-col--story">
          <h3 className="pl-title-heading">Story</h3>
          <p className="pl-title-story" data-testid="pl-title-story">
            {info.story || "No story for this one yet."}
          </p>
          {info.reason ? <p className="pl-title-reason">{info.reason}</p> : null}
        </div>
        {info.facts.length ? (
          <div className="pl-title-col">
            <h3 className="pl-title-heading">Details</h3>
            <dl className="pl-title-facts" data-testid="pl-title-facts">
              {info.facts.map(([label, value]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
          </div>
        ) : null}
        {info.people.length ? (
          <div className="pl-title-col">
            <h3 className="pl-title-heading">{info.peopleHeading}</h3>
            <ul className="pl-title-people" data-testid="pl-title-people">
              {info.people.map((person) => (
                <Person key={person.name} person={person} />
              ))}
            </ul>
          </div>
        ) : null}
      </>
    );
  } else if (error) {
    body = (
      <p className="pl-title-note" role="alert">
        {error}
      </p>
    );
  } else {
    body = (
      <p className="pl-title-note" role="status">
        Getting the details…
      </p>
    );
  }

  return (
    <section
      ref={panelRef}
      tabIndex={-1}
      className="pl-title-info"
      aria-label="Title details"
      data-theater-chrome="true"
      data-testid="pl-title-info"
    >
      <header className="pl-title-info-head">
        <h2>Title details</h2>
        {href ? (
          <a href={href} onClick={openPage} data-testid="pl-title-page">
            Leave and open its page
          </a>
        ) : null}
        <button
          type="button"
          className="pl-icon-btn"
          onClick={onClose}
          aria-label="Close title details"
          data-testid="pl-title-info-close"
        >
          <Icon name="close" />
        </button>
      </header>
      {/* Focusable, so the keyboard can scroll it. */}
      <div
        className="pl-title-info-body"
        tabIndex={0}
        role="group"
        aria-label="Story and cast"
        onKeyDown={keepScrollKeys}
      >
        {body}
      </div>
    </section>
  );
}

function FilmPanel({ ratingKey, ...rest }: Omit<Props, "episode">) {
  const { detail, error } = useTitleDetail({
    mediaType: "movie",
    itemId: ratingKey,
    idType: "rating_key",
  });
  return <Frame {...rest} info={detail ? filmInfo(detail) : null} error={error} />;
}

function EpisodePanel({ ratingKey, ...rest }: Omit<Props, "episode">) {
  const [info, setInfo] = useState<TitleInfo | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    let stopFollowing = () => {};
    const load = () => getLibraryEpisode(ratingKey);
    load()
      .then((payload) => {
        if (!active) return;
        setInfo(episodeInfo(payload));
        stopFollowing = followLateFacts(payload, load, (complete) => setInfo(episodeInfo(complete)));
      })
      .catch((err: unknown) => {
        if (active) setError((err as Error)?.message || "Could not load the details.");
      });
    return () => {
      active = false;
      stopFollowing();
    };
  }, [ratingKey]);
  return <Frame {...rest} info={info} error={error} />;
}

/**
 * What you're watching, along the bottom of the player under its controls, so a
 * look at the story or the cast doesn't stop the film.
 */
export default function TitleInfoPanel({ episode, ...props }: Props) {
  // Keyed: the next episode starts from its own details, never the last one's.
  return episode ? (
    <EpisodePanel key={props.ratingKey} {...props} />
  ) : (
    <FilmPanel key={props.ratingKey} {...props} />
  );
}
