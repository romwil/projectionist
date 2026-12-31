import { useEffect, useState, type KeyboardEvent } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { listCuratedLists, listLibraryPages, listPublishedCollections, listWatchlist } from "../api/client";
import LibraryBrowseNew from "../components/library/LibraryBrowseNew";
import { useAuthGate } from "../components/UserMenu";
import AppShell from "../layouts/AppShell";
import { ROUTES } from "../lib/backNav.js";
import { DEFAULT_LIBRARY_TAB_NEW, LIBRARY_TABS_NEW, parseLibraryTabNew } from "../lib/libraryTabs.js";
import CollectionsPage from "./CollectionsPage";
import LibraryPage from "./LibraryPage";
import ListsPage from "./ListsPage";
import ListsSettingsPage from "./settings/ListsSettingsPage";
import WatchlistSettingsPage from "./settings/WatchlistSettingsPage";

function countOf(data: any): number | null {
  if (Array.isArray(data)) return data.length;
  if (data && typeof data === "object") {
    if (Number.isFinite(Number(data.count))) return Number(data.count);
    if (Array.isArray(data.items)) return data.items.length;
  }
  return null;
}

/**
 * Library (design/specs/library.md): header, five tabs with counts, and Browse
 * first. My list, Shelves, Collections and Saved sit inside the shared layout.
 */
export default function LibraryHubPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { isOwner } = useAuthGate();
  const activeTab = parseLibraryTabNew(searchParams);
  const [counts, setCounts] = useState<Record<string, number | null>>({});

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      listWatchlist({}).catch(() => null),
      listCuratedLists().catch(() => null),
      listPublishedCollections().catch(() => null),
      listLibraryPages("").catch(() => null),
    ]).then(([watchlist, shelves, collections, saved]) => {
      if (cancelled) return;
      setCounts({
        watchlist: countOf(watchlist),
        shelves: countOf(shelves),
        collections: countOf(collections),
        saved: countOf(saved),
      });
    });
    return () => {
      cancelled = true;
    };
  }, []);

  function selectTab(tabId: string) {
    if (tabId === activeTab) return;
    const next = new URLSearchParams();
    if (tabId !== DEFAULT_LIBRARY_TAB_NEW) next.set("tab", tabId);
    const qs = next.toString();
    navigate(qs ? `${ROUTES.library}?${qs}` : ROUTES.library);
  }

  function onTabKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const last = LIBRARY_TABS_NEW.length - 1;
    let next = -1;
    if (event.key === "ArrowRight") next = index === last ? 0 : index + 1;
    if (event.key === "ArrowLeft") next = index === 0 ? last : index - 1;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = last;
    if (next < 0) return;
    event.preventDefault();
    selectTab(LIBRARY_TABS_NEW[next].id);
    document.getElementById(`library-tab-${LIBRARY_TABS_NEW[next].id}`)?.focus();
  }

  return (
    <AppShell
      className="app-root library-hub-page lib-page"
      testId="library-hub-page"
      variant="topbar"
      eyebrow="Your collection"
      title="Library"
      mainLandmark
    >
      <div className="lib-body">
        <div className="lib-tabs" role="tablist" aria-label="Library sections" data-testid="library-hub-tabs">
          {LIBRARY_TABS_NEW.map((tab, index) => {
            const on = activeTab === tab.id;
            const count = counts[tab.id];
            return (
              <button
                key={tab.id}
                id={`library-tab-${tab.id}`}
                type="button"
                role="tab"
                aria-selected={on}
                aria-controls="library-tab-panel"
                tabIndex={on ? 0 : -1}
                className={`lib-tab${on ? " is-on" : ""}`}
                data-testid={tab.testId}
                onClick={() => selectTab(tab.id)}
                onKeyDown={(event) => onTabKeyDown(event, index)}
              >
                {tab.label}
                {count ? <i className="lib-tab-count">{count}</i> : null}
              </button>
            );
          })}
        </div>
        <div id="library-tab-panel" role="tabpanel" aria-labelledby={`library-tab-${activeTab}`}>
          {activeTab === "browse" ? <div data-testid="library-hub-panel-browse"><LibraryBrowseNew isOwner={isOwner} /></div> : null}
          {activeTab === "watchlist" ? (
            <div data-testid="library-hub-panel-watchlist">
              <ListsPage
                embedded
                watchlistOnly
                onCountsChange={({ watchlist }) => {
                  if (typeof watchlist === "number") {
                    setCounts((prev) => ({ ...prev, watchlist }));
                  }
                }}
              />
              <div className="settings-shell library-embedded-settings">
                <WatchlistSettingsPage />
              </div>
            </div>
          ) : null}
          {activeTab === "shelves" ? (
            <div data-testid="library-hub-panel-shelves">
              <ListsPage
                embedded
                onCountsChange={({ lists, watchlist }) => {
                  setCounts((prev) => ({
                    ...prev,
                    ...(typeof lists === "number" ? { shelves: lists } : {}),
                    ...(typeof watchlist === "number" ? { watchlist } : {}),
                  }));
                }}
              />
              <div className="settings-shell library-embedded-settings">
                <ListsSettingsPage />
              </div>
            </div>
          ) : null}
          {activeTab === "collections" ? <div data-testid="library-hub-panel-collections"><CollectionsPage embedded /></div> : null}
          {activeTab === "saved" ? <LibraryPage embedded /> : null}
        </div>
      </div>
    </AppShell>
  );
}
