import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  getLiveWeatherAdmin,
  getSettings,
  getUserMemory,
  listUsers,
  patchAntennaSettings,
  saveLiveWeatherAdmin,
  saveSettings,
} from "../api/client";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import SettingsPageHeader from "../components/settings/SettingsPageHeader";
import RoomApprovalsPage from "./settings/RoomApprovalsPage";

/**
 * Admin → Youth (design/boards/settings-admin/admin-youth.html).
 * Youth accounts table + household Youth rules + fail-closed Youth memory review.
 */
type YouthUser = {
  id: string;
  is_youth?: boolean;
  display_name?: string;
  preferred_name?: string;
  curator_name?: string;
  created_at?: number;
};

type MemoryNote = {
  id: string;
  kind?: string;
  text?: string;
};

const RATING_OPTIONS = ["G", "PG", "PG-13", "R", "TV-Y", "TV-Y7", "TV-G", "TV-PG", "TV-14"];

export default function YouthReviewPage() {
  const [users, setUsers] = useState<YouthUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [selected, setSelected] = useState<YouthUser | null>(null);
  const [notes, setNotes] = useState<MemoryNote[]>([]);
  const [notesLoading, setNotesLoading] = useState(false);
  const [notesError, setNotesError] = useState("");
  const [memoryEnabled, setMemoryEnabled] = useState<boolean | null>(null);

  const [fullSettings, setFullSettings] = useState<Record<string, any> | null>(null);
  const [youthSettings, setYouthSettings] = useState<Record<string, any>>({});
  const [savingSettings, setSavingSettings] = useState(false);
  const [weatherAdmin, setWeatherAdmin] = useState<Record<string, any> | null>(null);
  const [savingWeather, setSavingWeather] = useState(false);
  const [youthUnrated, setYouthUnrated] = useState("allow");
  const [savingUnrated, setSavingUnrated] = useState(false);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      listUsers(),
      getSettings().catch(() => null),
      getLiveWeatherAdmin().catch(() => null),
    ])
      .then(([userData, settingsData, weatherData]) => {
        if (cancelled) return;
        const all = (userData?.items || userData || []) as YouthUser[];
        setUsers(all.filter((u) => u.is_youth));
        if (settingsData && typeof settingsData === "object") {
          const bag = settingsData as Record<string, any>;
          setFullSettings(bag);
          setYouthSettings(bag.youth || {});
          const unrated = String(bag.live_ota?.youth_unrated || "allow");
          setYouthUnrated(unrated === "block" ? "block" : "allow");
        }
        if (weatherData && typeof weatherData === "object") {
          setWeatherAdmin(weatherData as Record<string, any>);
        }
        setError("");
      })
      .catch(
        (err: unknown) =>
          !cancelled && setError(err instanceof Error ? err.message : "Could not load accounts."),
      )
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, []);

  const loadNotes = useCallback(async (user: YouthUser) => {
    setSelected(user);
    setNotesLoading(true);
    setNotesError("");
    setNotes([]);
    try {
      const data = await getUserMemory(user.id);
      setNotes((data?.notes || []) as MemoryNote[]);
      setMemoryEnabled(typeof data?.memory_enabled === "boolean" ? data.memory_enabled : null);
    } catch (err: any) {
      setNotesError(err instanceof Error ? err.message : "Could not load memory for this account.");
    } finally {
      setNotesLoading(false);
    }
  }, []);

  async function updateYouthSetting(patch: Record<string, unknown>, message: string) {
    const previous = youthSettings;
    const next = { ...youthSettings, ...patch };
    setYouthSettings(next);
    setSavingSettings(true);
    setStatusMessage("");
    try {
      const payload = fullSettings ? { ...fullSettings, youth: next } : { youth: next };
      const saved = (await saveSettings(payload)) as Record<string, any> | null;
      if (fullSettings) {
        setFullSettings(
          saved && typeof saved === "object" && saved.youth ? { ...payload, ...saved } : payload,
        );
      }
      setStatusMessage(message);
    } catch (err: unknown) {
      setYouthSettings(previous);
      setStatusMessage(err instanceof Error ? err.message : "Could not save Youth setting.");
    } finally {
      setSavingSettings(false);
    }
  }

  async function saveYouthUnrated(next: "allow" | "block") {
    const previous = youthUnrated;
    setYouthUnrated(next);
    setSavingUnrated(true);
    setStatusMessage("");
    try {
      const saved = (await patchAntennaSettings({ youth_unrated: next })) as {
        live_ota?: { youth_unrated?: string };
      };
      const value = saved?.live_ota?.youth_unrated === "block" ? "block" : "allow";
      setYouthUnrated(value);
      setFullSettings((prev) =>
        prev ? { ...prev, live_ota: { ...(prev.live_ota || {}), youth_unrated: value } } : prev,
      );
      setStatusMessage(
        value === "block"
          ? "Youth accounts hide antenna programmes with no rating."
          : "Youth accounts can watch antenna programmes with no rating.",
      );
    } catch (err: unknown) {
      setYouthUnrated(previous);
      setStatusMessage(
        err instanceof Error ? err.message : "Could not save the antenna Youth rule.",
      );
    } finally {
      setSavingUnrated(false);
    }
  }

  async function toggleWeatherYouthHeadlines() {
    if (!weatherAdmin || savingWeather) return;
    const nextValue = !weatherAdmin.youth_headlines;
    setSavingWeather(true);
    setStatusMessage("");
    try {
      const updated = (await saveLiveWeatherAdmin({ youth_headlines: nextValue })) as Record<
        string,
        any
      >;
      setWeatherAdmin((prev) => ({ ...(prev || {}), ...updated, youth_headlines: nextValue }));
      setStatusMessage(
        nextValue
          ? "Youth members can see news headlines on the Weather Channel."
          : "Youth members do not see news headlines on the Weather Channel.",
      );
    } catch (err: unknown) {
      setStatusMessage(err instanceof Error ? err.message : "Could not save Weather headlines.");
    } finally {
      setSavingWeather(false);
    }
  }

  const maxRating = String(youthSettings?.max_content_rating || "PG-13");
  const youthMemoryOn = Boolean(youthSettings?.memory_enabled);

  return (
    <div className="dash-page settings-stack" data-testid="youth-review-page">
      <SettingsPageHeader title="Youth" testId="youth-review-header">
        Youth-safe accounts: what they see, and what they have to ask for.
      </SettingsPageHeader>
      <AdminStatusStrip testId="people-youth-status">
        {`${users.length} Youth ${users.length === 1 ? "account" : "accounts"}. Cap: ${String(youthSettings?.max_content_rating || "PG-13")}.`}
      </AdminStatusStrip>

      {statusMessage ? (
        <p className="status status-success" data-testid="youth-settings-status">
          {statusMessage}
        </p>
      ) : null}

      <section className="ay-card ay-card-mb" data-testid="youth-accounts-card">
        <p className="ay-ch">Youth accounts</p>
        {loading ? (
          <p className="ay-empty">Loading accounts…</p>
        ) : error ? (
          <p className="dash-panel-error ay-empty">{error}</p>
        ) : !users.length ? (
          <p className="ay-empty" data-testid="youth-review-empty">
            No Youth-flagged accounts yet. Flag an account as Youth in Members to manage it here.
          </p>
        ) : (
          <div className="ay-tbl-wrap">
            <table className="ay-tbl" data-testid="youth-accounts-table">
              <thead>
                <tr>
                  <th>Member</th>
                  <th>Curator</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {users.map((user) => {
                  const name = user.display_name || user.preferred_name || user.id;
                  const initial = name.charAt(0).toUpperCase();
                  return (
                    <tr key={user.id} data-testid={`youth-account-row-${user.id}`}>
                      <td>
                        <div className="ay-who">
                          <span className="ay-av ay-av-youth" aria-hidden="true">
                            {initial}
                          </span>
                          <div className="ay-who-meta">
                            <strong>{name}</strong>
                            <span className="ay-who-sub">Youth-safe · up to {maxRating}</span>
                          </div>
                        </div>
                      </td>
                      <td className="ay-muted">{user.curator_name || "Household default"}</td>
                      <td>
                        <button
                          type="button"
                          className={`ghost youth-review-user ${selected?.id === user.id ? "is-active" : ""}`}
                          data-testid={`youth-review-user-${user.id}`}
                          onClick={() => loadNotes(user)}
                        >
                          Review memory
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="ay-g2">
        <section className="ay-card" data-testid="youth-rules-card">
          <p className="ay-ch">Rules for every youth member</p>

          <div className="ay-row">
            <div className="ay-row-copy">
              <label className="ay-row-title" htmlFor="youth-max-rating-select">
                Maximum content rating
              </label>
              <p className="ay-row-desc">
                Unrated titles and anything above this cap stay hidden (fail-closed).
              </p>
            </div>
            <select
              id="youth-max-rating-select"
              className="ay-sel"
              data-testid="youth-max-rating"
              value={maxRating}
              disabled={savingSettings}
              onChange={(event) => {
                const nextRating = event.target.value;
                void updateYouthSetting(
                  { max_content_rating: nextRating },
                  `Youth max rating set to ${nextRating}.`,
                );
              }}
            >
              {RATING_OPTIONS.map((rating) => (
                <option key={rating} value={rating}>
                  {rating}
                </option>
              ))}
            </select>
          </div>

          <div className="ay-row" data-testid="youth-antenna-unrated-field">
            <div className="ay-row-copy">
              <label className="ay-row-title" htmlFor="youth-antenna-unrated">
                Antenna programmes with no rating
              </label>
              <p className="ay-row-desc">
                A programme above their rating stays hidden. Unrated antenna programmes follow this
                rule. Antenna itself lives on{" "}
                <Link to="/admin/live/antenna">Live &amp; Lobby → Antenna</Link>.
              </p>
            </div>
            <select
              id="youth-antenna-unrated"
              className="ay-sel"
              data-testid="youth-antenna-unrated"
              value={youthUnrated}
              disabled={savingUnrated}
              onChange={(event) => {
                const next = event.target.value === "block" ? "block" : "allow";
                void saveYouthUnrated(next);
              }}
            >
              <option value="allow">Allow unrated antenna programmes</option>
              <option value="block">Hide unrated antenna programmes</option>
            </select>
          </div>

          <div className="ay-row">
            <div className="ay-row-copy">
              <p className="ay-row-title">Curator memory for Youth accounts</p>
              <p className="ay-row-desc">
                Off by default. When on, notes saved since Youth mode started can be reviewed here.
              </p>
            </div>
            <div className="ay-row-actions">
              <button
                type="button"
                role="switch"
                aria-checked={youthMemoryOn}
                aria-label="Curator memory for Youth accounts"
                data-testid="youth-memory-toggle"
                className={`kit-switch ${youthMemoryOn ? "is-on" : ""}`}
                disabled={savingSettings}
                onClick={() =>
                  void updateYouthSetting(
                    { memory_enabled: !youthMemoryOn },
                    !youthMemoryOn ? "Youth memory is on." : "Youth memory is off.",
                  )
                }
              />
            </div>
          </div>

          <div className="ay-row" data-testid="youth-chat-route-field">
            <div className="ay-row-copy">
              <label className="ay-row-title" htmlFor="youth-chat-route">
                Youth chat model
              </label>
              <p className="ay-row-desc">
                Youth chats never use the household AI model from System → Connections.
              </p>
            </div>
            <select
              id="youth-chat-route"
              className="ay-sel"
              data-testid="youth-chat-route"
              value={youthSettings?.chat_route === "local" ? "local" : "none"}
              disabled={savingSettings}
              onChange={(event) => {
                const chat_route = event.target.value;
                void updateYouthSetting(
                  { chat_route },
                  chat_route === "local"
                    ? "Youth chat uses your local model once its address and name are filled in."
                    : "Youth chat is off.",
                );
              }}
            >
              <option value="none">None: no model, chat explains why</option>
              <option value="local">A model on my home network</option>
            </select>
          </div>
          {youthSettings?.chat_route === "local" ? (
            <div className="ay-row" data-testid="youth-local-model-fields">
              <div className="ay-row-copy">
                <label className="ay-row-title" htmlFor="youth-local-base-url">
                  Local model address
                </label>
                <p className="ay-row-desc">Must be on the home network.</p>
              </div>
              <input
                id="youth-local-base-url"
                className="ay-inp"
                data-testid="youth-local-base-url"
                value={youthSettings?.local_base_url || ""}
                onChange={(event) =>
                  setYouthSettings({ ...youthSettings, local_base_url: event.target.value })
                }
                onBlur={() =>
                  void updateYouthSetting(
                    { local_base_url: youthSettings?.local_base_url || "" },
                    "Saved the local model address.",
                  )
                }
              />
            </div>
          ) : null}
          {youthSettings?.chat_route === "local" ? (
            <div className="ay-row">
              <div className="ay-row-copy">
                <label className="ay-row-title" htmlFor="youth-local-model">
                  Local model name
                </label>
              </div>
              <input
                id="youth-local-model"
                className="ay-inp"
                data-testid="youth-local-model"
                value={youthSettings?.local_model || ""}
                onChange={(event) =>
                  setYouthSettings({ ...youthSettings, local_model: event.target.value })
                }
                onBlur={() =>
                  void updateYouthSetting(
                    { local_model: youthSettings?.local_model || "" },
                    "Saved the local model name.",
                  )
                }
              />
            </div>
          ) : null}

          <div className="ay-row">
            <div className="ay-row-copy">
              <p className="ay-row-title">Weather headlines</p>
              <p className="ay-row-desc">
                Youth members can see news headlines on the Weather Channel.
              </p>
            </div>
            <div className="ay-row-actions">
              <button
                type="button"
                role="switch"
                aria-checked={Boolean(weatherAdmin?.youth_headlines)}
                aria-label="Weather headlines for youth members"
                data-testid="youth-weather-headlines-toggle"
                className={`kit-switch ${weatherAdmin?.youth_headlines ? "is-on" : ""}`}
                disabled={
                  savingWeather || !weatherAdmin || weatherAdmin?.headlines_enabled === false
                }
                onClick={() => void toggleWeatherYouthHeadlines()}
              />
            </div>
          </div>
        </section>

        <div className="ay-stack">
          <section className="ay-card" data-testid="youth-review-notes">
            <p className="ay-ch">Curator memory review</p>
            <div className="ay-notes-panel">
              {!selected ? (
                <p className="ay-muted">
                  Select a Youth account above to review curator notes saved since Youth mode
                  started.
                </p>
              ) : notesLoading ? (
                <p className="ay-muted">Loading memory…</p>
              ) : notesError ? (
                <p className="dash-panel-error">{notesError}</p>
              ) : !notes.length ? (
                <p className="ay-muted" data-testid="youth-review-notes-empty">
                  No memory notes saved for {selected.display_name || "this account"} since Youth
                  mode started.
                  {memoryEnabled === false ? " Curator memory is off for Youth accounts." : ""}
                </p>
              ) : (
                notes.map((note) => (
                  <article key={note.id} className="youth-review-note">
                    <p className="youth-review-note-kind">{note.kind || "note"}</p>
                    <p>{note.text}</p>
                  </article>
                ))
              )}
            </div>
            <p className="ay-guard-text youth-review-guard" data-testid="youth-review-guard">
              Review is limited to accounts flagged as <strong>Youth</strong>, and only shows
              curator notes saved after the account entered Youth mode. Turning Youth mode on never
              opens memory from before. Adult members&rsquo; private memory is never shown to
              owners.
            </p>
          </section>
        </div>
      </div>
      <RoomApprovalsPage />
    </div>
  );
}
