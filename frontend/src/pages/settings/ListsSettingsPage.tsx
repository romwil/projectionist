import { useCallback, useEffect, useState } from "react";
import {
  addCuratedListItem,
  createCuratedList,
  deleteCuratedList,
  deleteCuratedListItem,
  formatApiError,
  getCuratedList,
  listCuratedLists,
  listWatchlist,
  updateCuratedList,
} from "../../api/client";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsPanel from "../../components/settings/SettingsPanel";
import { ActionError, EmptyState, Skeleton } from "../../components/states";

export default function ListsSettingsPage() {
  const { confirm, modal } = useConfirmModal();
  const [lists, setLists] = useState<any[]>([]);
  const [selectedId, setSelectedId] = useState<any | null>(null);
  const [detail, setDetail] = useState<any | null>(null);
  const [watchlistPins, setWatchlistPins] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<any | null>(null);
  const [newName, setNewName] = useState("");
  const [renameValue, setRenameValue] = useState("");
  const [manualTitle, setManualTitle] = useState("");
  const [manualMediaType, setManualMediaType] = useState("movie");
  const [manualTmdbId, setManualTmdbId] = useState("");
  const [manualTvdbId, setManualTvdbId] = useState("");
  const [watchlistPick, setWatchlistPick] = useState("");

  const refreshLists = useCallback(async () => {
    const next = await listCuratedLists();
    setLists(next.items || []);
    return next.items || [];
  }, []);

  const refreshDetail = useCallback(async (listId: any) => {
    if (!listId) {
      setDetail(null);
      return;
    }
    const next = await getCuratedList(listId);
    setDetail(next);
    setRenameValue(next?.name || "");
  }, []);

  const bootstrap = useCallback(async () => {
    setLoading(true);
    try {
      const [items, watchlist] = await Promise.all([refreshLists(), listWatchlist().catch(() => ({ items: [] }))]);
      setWatchlistPins(watchlist.items || []);
      const nextSelected = selectedId && items.some((item: any) => item.id === selectedId) ? selectedId : items[0]?.id || null;
      setSelectedId(nextSelected);
      if (nextSelected) {
        await refreshDetail(nextSelected);
      } else {
        setDetail(null);
      }
      setMessage(null);
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setLoading(false);
    }
  }, [refreshDetail, refreshLists, selectedId]);

  useEffect(() => {
    bootstrap();
    // Intentionally mount-only; select changes load via handlers.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleCreate(event: any) {
    event.preventDefault();
    const name = newName.trim();
    if (!name) return;
    setSaving(true);
    setMessage(null);
    try {
      const created = await createCuratedList({ name });
      setNewName("");
      await refreshLists();
      setSelectedId(created.id);
      await refreshDetail(created.id);
      setMessage({ type: "success", text: `Created “${created.name}”.` });
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setSaving(false);
    }
  }

  async function handleRename(event: any) {
    event.preventDefault();
    if (!selectedId) return;
    const name = renameValue.trim();
    if (!name) return;
    setSaving(true);
    setMessage(null);
    try {
      const updated = await updateCuratedList(selectedId, { name });
      await refreshLists();
      setDetail(updated);
      setMessage({ type: "success", text: "List renamed." });
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setSaving(false);
    }
  }

  async function handleDeleteList() {
    if (!selectedId || !detail) return;
    if (
      !(await confirm({
        title: "Delete list",
        body: `Delete list “${detail.name}”?`,
        confirmLabel: "Delete list",
        danger: true,
      }))
    ) {
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      await deleteCuratedList(selectedId);
      const items = await refreshLists();
      const nextId = items[0]?.id || null;
      setSelectedId(nextId);
      await refreshDetail(nextId);
      setMessage({ type: "success", text: "List deleted." });
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setSaving(false);
    }
  }

  async function handleSelect(listId: any) {
    setSelectedId(listId);
    setMessage(null);
    try {
      await refreshDetail(listId);
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    }
  }

  async function handleAddManual(event: any) {
    event.preventDefault();
    if (!selectedId) return;
    const title = manualTitle.trim();
    const tmdbId = manualTmdbId.trim() ? Number(manualTmdbId) : null;
    const tvdbId = manualTvdbId.trim() ? Number(manualTvdbId) : null;
    if (!title || (!tmdbId && !tvdbId)) {
      setMessage({ type: "error", text: "Title and a TMDB or TVDB id are required." });
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      await addCuratedListItem(selectedId, {
        title,
        media_type: manualMediaType,
        tmdb_id: tmdbId,
        tvdb_id: tvdbId,
      });
      setManualTitle("");
      setManualTmdbId("");
      setManualTvdbId("");
      await Promise.all([refreshLists(), refreshDetail(selectedId)]);
      setMessage({ type: "success", text: `Added “${title}”.` });
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setSaving(false);
    }
  }

  async function handleAddFromWatchlist(event: any) {
    event.preventDefault();
    if (!selectedId || !watchlistPick) return;
    const pin = watchlistPins.find((entry) => entry.id === watchlistPick);
    if (!pin) return;
    setSaving(true);
    setMessage(null);
    try {
      await addCuratedListItem(selectedId, {
        title: pin.title,
        media_type: pin.media_type,
        tmdb_id: pin.tmdb_id ?? null,
        tvdb_id: pin.tvdb_id ?? null,
      });
      setWatchlistPick("");
      await Promise.all([refreshLists(), refreshDetail(selectedId)]);
      setMessage({ type: "success", text: `Added “${pin.title}” from watchlist.` });
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setSaving(false);
    }
  }

  async function handleRemoveItem(item: any) {
    if (!selectedId) return;
    setSaving(true);
    setMessage(null);
    try {
      await deleteCuratedListItem(selectedId, item.id);
      await Promise.all([refreshLists(), refreshDetail(selectedId)]);
      setMessage({ type: "success", text: `Removed “${item.title}”.` });
    } catch (error: unknown) {
      setMessage({ type: "error", text: formatApiError(error) });
    } finally {
      setSaving(false);
    }
  }

  if (loading && !lists.length) {
    return (
      <div className="settings-stack" data-testid="settings-lists">
        <SettingsPageHeader title="Lists">Named shelves on Projectionist.</SettingsPageHeader>
        <Skeleton kind="row" count={3} testId="lists-settings-loading" label="Loading lists" />
        {modal}
      </div>
    );
  }

  return (
    <div className="settings-stack" data-testid="settings-lists">
      <SettingsPageHeader title="Lists" testId="settings-lists-header">
        Named shelves on Projectionist. Lists stay local for now — Plex Discover personal Lists have no
        public publish API yet.
      </SettingsPageHeader>

      <SettingsPanel title="Create a list">
        <form className="settings-form lists-create-form" onSubmit={handleCreate} data-testid="lists-create-form">
          <label>
            New list name
            <input
              type="text"
              value={newName}
              onChange={(event) => setNewName(event.target.value)}
              placeholder="Weekend sci-fi"
              data-testid="lists-create-name"
              disabled={saving}
            />
          </label>
          <div className="config-actions">
            <button type="submit" className="primary" disabled={saving || !newName.trim()} data-testid="lists-create-submit">
              Create list
            </button>
          </div>
        </form>
      </SettingsPanel>

      <div className="lists-layout">
        <div className="settings-subsection kit-card" data-testid="lists-index">
          <h3>Your lists</h3>
          {lists.length ? (
            <ul className="lists-index-list">
              {lists.map((list) => (
                <li key={list.id}>
                  <button
                    type="button"
                    className={`lists-index-item ${selectedId === list.id ? "lists-index-item-active" : ""}`}
                    data-testid={`lists-select-${list.id}`}
                    onClick={() => handleSelect(list.id)}
                  >
                    <span className="lists-index-name">{list.name}</span>
                    <span className="lists-index-count">{list.item_count ?? 0}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState
              title="No lists yet"
              body="Create one above. Lists group titles for a night or a course."
              testId="lists-settings-none"
            />
          )}
        </div>

        {detail ? (
          <div className="settings-subsection kit-card" data-testid="lists-detail">
            <h3>{detail.name}</h3>
            <form className="settings-form" onSubmit={handleRename}>
              <label>
                Rename
                <input
                  type="text"
                  value={renameValue}
                  onChange={(event) => setRenameValue(event.target.value)}
                  data-testid="lists-rename-input"
                  disabled={saving}
                />
              </label>
              <div className="config-actions">
                <button type="submit" disabled={saving || !renameValue.trim()} data-testid="lists-rename-submit">
                  Save name
                </button>
                <button
                  type="button"
                  className="ghost"
                  disabled={saving}
                  data-testid="lists-delete"
                  onClick={handleDeleteList}
                >
                  Delete list
                </button>
              </div>
            </form>

            <ul className="lists-item-list" data-testid="lists-items">
              {(detail.items || []).map((item: any) => (
                <li key={item.id} className="lists-item-row">
                  <div>
                    <span className="lists-item-title">{item.title}</span>
                    <span className="lists-item-meta">
                      {item.media_type === "show" ? "Show" : "Movie"}
                      {item.library_item_id ? " · in library" : ""}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="ghost"
                    data-testid={`lists-remove-${item.id}`}
                    disabled={saving}
                    onClick={() => handleRemoveItem(item)}
                    aria-label={`Remove ${item.title}`}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
            {!detail.items?.length ? (
              <EmptyState title="This list is empty" body="Add a title above." testId="lists-settings-detail-none" />
            ) : null}

            <form className="settings-form" onSubmit={handleAddFromWatchlist} data-testid="lists-add-watchlist-form">
              <label>
                Add from watchlist
                <select
                  value={watchlistPick}
                  onChange={(event) => setWatchlistPick(event.target.value)}
                  data-testid="lists-watchlist-select"
                  disabled={saving || !watchlistPins.length}
                >
                  <option value="">
                    {watchlistPins.length ? "Choose a pin…" : "No watchlist pins"}
                  </option>
                  {watchlistPins.map((pin) => (
                    <option key={pin.id} value={pin.id}>
                      {pin.title}
                    </option>
                  ))}
                </select>
              </label>
              <div className="config-actions">
                <button type="submit" disabled={saving || !watchlistPick} data-testid="lists-add-watchlist">
                  Add from watchlist
                </button>
              </div>
            </form>

            <form className="settings-form" onSubmit={handleAddManual} data-testid="lists-add-manual-form">
              <label>
                Title
                <input
                  type="text"
                  value={manualTitle}
                  onChange={(event) => setManualTitle(event.target.value)}
                  data-testid="lists-manual-title"
                  disabled={saving}
                />
              </label>
              <label>
                Media type
                <select
                  value={manualMediaType}
                  onChange={(event) => setManualMediaType(event.target.value)}
                  data-testid="lists-manual-media-type"
                  disabled={saving}
                >
                  <option value="movie">Movie</option>
                  <option value="show">Show</option>
                </select>
              </label>
              <label>
                TMDB id
                <input
                  type="number"
                  value={manualTmdbId}
                  onChange={(event) => setManualTmdbId(event.target.value)}
                  data-testid="lists-manual-tmdb"
                  disabled={saving}
                />
              </label>
              <label>
                TVDB id
                <input
                  type="number"
                  value={manualTvdbId}
                  onChange={(event) => setManualTvdbId(event.target.value)}
                  data-testid="lists-manual-tvdb"
                  disabled={saving}
                />
              </label>
              <div className="config-actions">
                <button type="submit" disabled={saving} data-testid="lists-add-manual">
                  Add title
                </button>
              </div>
            </form>
          </div>
        ) : null}
      </div>

      {message?.type === "error" ? (
        <ActionError message={message.text} testId="lists-message" />
      ) : message ? (
        <p className="status" data-testid="lists-message">
          {message.text}
        </p>
      ) : null}
      {modal}
    </div>
  );
}
