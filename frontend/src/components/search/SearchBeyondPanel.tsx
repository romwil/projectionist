import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import type { Features, LibraryItem } from "../../api/types";
import { confirmAction, proposeAction } from "../../api/client";
import {
  ASK_OWNER_COPY,
  alreadyInArrMessage,
  buildProposeActionBody,
  isAddableToRadarr,
  isAddableToSonarr,
  isAlreadyInArr,
  isRequestableInSeerr,
  itemIsAlreadyQueued,
  requestPathFromFeatures,
  resolveAddCapability,
  serviceLabelForTarget,
} from "../../lib/addActions";
import {
  BEYOND_STATUS,
  beyondAffordancePlacement,
  beyondCtaLabel,
  beyondEmptyMessage,
  beyondErrorNote,
  beyondSectionSubtitle,
  beyondUnavailableNote,
  isBeyondItemAcquirable,
  shouldShowBeyondAffordance,
} from "../../lib/beyondSearch";
import { itemHasLibraryIdentity } from "../../lib/titleAvailability";
import { titleDetailTo } from "../../lib/titleLinks";
import { searchItemKey } from "../../lib/searchNew";
import PosterArt from "../PosterArt";
import RequestRulesHint from "../RequestRulesHint";
import { useRequestRules } from "../../hooks/useRequestRules";
import { seerrConfirmCopy, titleIsHeld, waitingLabel } from "../../lib/requestRules";

export interface BeyondState {
  status: string;
  items: LibraryItem[];
  total: number;
}

interface SearchBeyondPanelProps {
  query: string;
  hasLibraryResults: boolean;
  beyond: BeyondState;
  features: Features | null;
  userRole: string;
  isYouth: boolean;
  multiUserEnabled: boolean;
  autoconfirmAdds: boolean;
  onSearchBeyond: () => void;
}

type CardActionState =
  | { state: "idle" }
  | { state: "busy" }
  | { state: "done"; label: string }
  | { state: "error"; message: string };

function pickTarget(
  item: LibraryItem,
  capability: ReturnType<typeof resolveAddCapability>,
): "seerr" | "radarr" | "sonarr" | null {
  if (capability.canRequest && isRequestableInSeerr(item)) return "seerr";
  if (capability.canAdd && isAddableToRadarr(item)) return "radarr";
  if (capability.canAdd && isAddableToSonarr(item)) return "sonarr";
  return null;
}

export default function SearchBeyondPanel({
  query,
  hasLibraryResults,
  beyond,
  features,
  userRole,
  isYouth,
  multiUserEnabled,
  autoconfirmAdds,
  onSearchBeyond,
}: SearchBeyondPanelProps) {
  const location = useLocation();
  const [cardActions, setCardActions] = useState<Record<string, CardActionState>>({});
  const [statusNotice, setStatusNotice] = useState("");
  const requestPath = requestPathFromFeatures(features);
  const capability = resolveAddCapability({
    role: userRole,
    requestPath,
    multiUserEnabled,
    isYouth,
    autoconfirmAdds,
  });
  const requestRules = useRequestRules(Boolean(capability.canRequest && userRole !== "owner"));

  const unavailable = beyond.status === BEYOND_STATUS.unavailable;
  const showAffordance = shouldShowBeyondAffordance({ q: query, unavailable });

  if (!query.trim()) return null;

  if (unavailable) {
    return (
      <section className="sr-beyond sr-beyond--note" data-testid="search-beyond">
        <p className="sr-beyond__note" role="status">
          {beyondUnavailableNote()}
        </p>
      </section>
    );
  }

  if (!showAffordance) return null;

  const placement = beyondAffordancePlacement({ hasLibraryResults });
  const isProminent = placement === "prominent";

  async function handleAcquire(
    item: LibraryItem,
    key: string,
    target: "seerr" | "radarr" | "sonarr",
  ) {
    const label = item.title || "this title";
    const service = serviceLabelForTarget(target);
    setCardActions((prev) => ({ ...prev, [key]: { state: "busy" } }));
    setStatusNotice("");
    try {
      const proposal = await proposeAction(buildProposeActionBody(item, target));
      if (isAlreadyInArr(proposal)) {
        const msg = alreadyInArrMessage(proposal, { label, service });
        setCardActions((prev) => ({ ...prev, [key]: { state: "done", label: "In queue" } }));
        setStatusNotice(msg);
        return;
      }
      const confirm = await confirmAction(proposal.confirmation_token);
      if (isAlreadyInArr(confirm)) {
        const msg = alreadyInArrMessage(confirm, { label, service });
        setCardActions((prev) => ({ ...prev, [key]: { state: "done", label: "In queue" } }));
        setStatusNotice(msg);
        return;
      }
      const seerrCopy = target === "seerr" ? seerrConfirmCopy(confirm, label) : null;
      const doneLabel = seerrCopy ? seerrCopy.label : "Added";
      setCardActions((prev) => ({ ...prev, [key]: { state: "done", label: doneLabel } }));
      setStatusNotice(seerrCopy ? seerrCopy.notice : `Added “${label}” to ${service}.`);
    } catch (err) {
      const message =
        (err as { message?: string })?.message ||
        `Could not ${target === "seerr" ? "request" : "add"} this title.`;
      setCardActions((prev) => ({ ...prev, [key]: { state: "error", message } }));
    }
  }

  if (beyond.status === BEYOND_STATUS.idle) {
    return (
      <section
        className={`sr-beyond ${isProminent ? "sr-beyond--prominent" : "sr-beyond--secondary"}`}
        aria-labelledby="sr-beyond-cta-heading"
        data-testid="search-beyond"
      >
        <div className="sr-beyond__cta-row">
          <div className="sr-beyond__cta-copy">
            <span className="material-symbols-outlined sr-beyond__cta-icon" aria-hidden="true">
              add_circle
            </span>
            <div>
              <h2 id="sr-beyond-cta-heading" className="sr-beyond__cta-title">
                {beyondCtaLabel({ q: query })}
              </h2>
              <p className="sr-beyond__cta-sub">
                Find titles you don&apos;t have yet, then request them for the household.
              </p>
            </div>
          </div>
          <button
            type="button"
            className={isProminent ? "sr-btn sr-btn--primary" : "sr-btn sr-btn--outline"}
            onClick={onSearchBeyond}
          >
            Search beyond →
          </button>
        </div>
      </section>
    );
  }

  return (
    <section
      className="sr-beyond sr-beyond--results"
      aria-labelledby="sr-beyond-results-heading"
      data-testid="search-beyond"
    >
      <div className="sr-section-head">
        <div>
          <h2 id="sr-beyond-results-heading" className="sr-section-title">
            Beyond your collection
          </h2>
          <p className="sr-section-sub">{beyondSectionSubtitle({ q: query })}</p>
        </div>
      </div>

      <RequestRulesHint
        remainingCopy={requestRules.remainingCopy}
        ownerName={requestRules.ownerName}
        heldTitles={requestRules.heldTitles}
      />

      {statusNotice ? (
        <p className="sr-beyond__status" role="status">
          {statusNotice}
        </p>
      ) : null}

      {beyond.status === BEYOND_STATUS.loading ? (
        <div
          className="sr-poster-grid sr-poster-grid--beyond"
          aria-busy="true"
          aria-label="Searching beyond your collection"
        >
          {Array.from({ length: 7 }).map((_, idx) => (
            <div key={idx} className="sr-skeleton-card">
              <div className="sr-skeleton-poster" />
              <div className="sr-skeleton-line" />
              <div className="sr-skeleton-line sr-skeleton-line--short" />
            </div>
          ))}
        </div>
      ) : null}

      {beyond.status === BEYOND_STATUS.error ? (
        <div className="sr-beyond__feedback">
          <p className="sr-beyond__note">{beyondErrorNote()}</p>
          <button type="button" className="sr-btn sr-btn--outline" onClick={onSearchBeyond}>
            Try again
          </button>
        </div>
      ) : null}

      {beyond.status === BEYOND_STATUS.empty ? (
        <p className="sr-beyond__note">{beyondEmptyMessage({ q: query })}</p>
      ) : null}

      {beyond.status === BEYOND_STATUS.loaded ? (
        <div className="sr-poster-grid sr-poster-grid--beyond">
          {beyond.items.map((item, idx) => {
            const key = searchItemKey(item) || `beyond-${idx}`;
            const actionState = cardActions[key] || { state: "idle" };
            const inLibrary = itemHasLibraryIdentity(item);
            const queued = itemIsAlreadyQueued(item);
            const acquirable = isBeyondItemAcquirable(item);
            const target = acquirable ? pickTarget(item, capability) : null;
            const detailTo = inLibrary ? titleDetailTo(item, location) : null;

            return (
              <article key={key} className="sr-beyond-card">
                <div className="sr-beyond-card__poster">
                  {detailTo ? (
                    <Link to={detailTo} className="sr-card__poster-link">
                      <PosterArt
                        posterUrl={item.poster_url}
                        title={item.title}
                        year={item.year}
                        itemId={item.tmdb_id || item.tvdb_id || key}
                      />
                    </Link>
                  ) : (
                    <PosterArt
                      posterUrl={item.poster_url}
                      title={item.title}
                      year={item.year}
                      itemId={item.tmdb_id || item.tvdb_id || key}
                    />
                  )}
                </div>
                <div className="sr-card__meta">
                  <div className="sr-card__title" title={item.title || ""}>
                    {detailTo ? (
                      <Link to={detailTo} className="sr-card__title-link">
                        {item.title}
                      </Link>
                    ) : (
                      item.title
                    )}
                  </div>
                  <div className="sr-card__sub">
                    {[item.year, item.media_type === "show" ? "TV" : "Movie"]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </div>
                <div className="sr-beyond-card__action">
                  {actionState.state === "done" ? (
                    <span className="sr-beyond-card__pill sr-beyond-card__pill--done">
                      {actionState.label}
                    </span>
                  ) : inLibrary ? (
                    <span className="sr-beyond-card__pill">In your library</span>
                  ) : queued ? (
                    <span className="sr-beyond-card__pill">In queue</span>
                  ) : titleIsHeld(item.title, requestRules.heldTitles) ? (
                    <span className="sr-beyond-card__pill sr-beyond-card__pill--done">
                      {waitingLabel(requestRules.ownerName)}
                    </span>
                  ) : target ? (
                    <button
                      type="button"
                      className="sr-beyond-card__btn"
                      disabled={actionState.state === "busy"}
                      onClick={() => handleAcquire(item, key, target)}
                    >
                      {actionState.state === "busy"
                        ? target === "seerr"
                          ? "Requesting…"
                          : "Adding…"
                        : target === "seerr"
                          ? "Request →"
                          : "Add"}
                    </button>
                  ) : capability.showGuidedCopy && acquirable ? (
                    <span className="sr-beyond-card__guided">{ASK_OWNER_COPY}</span>
                  ) : null}
                  {actionState.state === "error" ? (
                    <span className="sr-beyond-card__err" role="alert">
                      {actionState.message}
                    </span>
                  ) : null}
                </div>
              </article>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}
