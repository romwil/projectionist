import { useCallback, useEffect, useRef, useState } from "react";
import { Link, NavLink, useNavigate, useParams } from "react-router-dom";
import {
  getStudioChannel,
  patchStudioChannel,
  rebuildStudioChannel,
  type StudioChannelDetail,
  type StudioPreviewEdits,
} from "../../../api/liveStudio";
import { shortDate } from "../../../lib/liveStudio";
import { toast } from "../../../lib/toast";
import StudioLogo from "./StudioLogo";
import StudioPool from "./StudioPool";
import StudioSchedule from "./StudioSchedule";
import StudioProgramme from "./StudioProgramme";
import StudioLook from "./StudioLook";
import StudioPreview from "./StudioPreview";
import {
  StudioContext,
  studioPath,
  type SaveState,
  type StudioContextValue,
} from "./studioContext";

export const STUDIO_TABS = [
  { id: "pool", label: "Pool" },
  { id: "schedule", label: "Schedule" },
  { id: "programme", label: "Programme" },
  { id: "look", label: "Look & health" },
] as const;

export type StudioTabId = (typeof STUDIO_TABS)[number]["id"];

function errorText(error: unknown): string {
  return String((error as { message?: string })?.message || "Something went wrong. Try again.");
}

const POLL_MS = 2000;

/**
 * Admin → Live → a channel: the Channel Studio (design/boards/live-studio). Its own page with
 * the header (logo, name, Saved, Rebuild, On air), the tabs, and the preview pane beside every
 * tab (a dock on phones).
 */
export default function LiveStudioPage() {
  const { channelId = "", tab = "pool" } = useParams();
  const navigate = useNavigate();
  const [channel, setChannel] = useState<StudioChannelDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [draft, setDraft] = useState<StudioPreviewEdits | null>(null);
  const pending = useRef(0);

  const reload = useCallback(async () => {
    try {
      setChannel(await getStudioChannel(channelId));
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
  }, [channelId]);

  useEffect(() => {
    setChannel(null);
    void reload();
  }, [reload]);

  const rebuilding = channel?.job?.state === "running";
  useEffect(() => {
    if (!rebuilding) return undefined;
    const timer = window.setTimeout(() => void reload(), POLL_MS);
    return () => window.clearTimeout(timer);
  }, [rebuilding, channel, reload]);

  const save = useCallback(
    async <T,>(work: () => Promise<T>): Promise<T | undefined> => {
      pending.current += 1;
      setSaveState("saving");
      try {
        const result = await work();
        await reload();
        pending.current -= 1;
        if (pending.current === 0) setSaveState("saved");
        return result;
      } catch (err) {
        pending.current -= 1;
        setSaveState("error");
        toast({ text: errorText(err), tone: "error" });
        await reload();
        return undefined;
      }
    },
    [reload],
  );

  const shownState: SaveState = draft ? "draft" : saveState;

  if (error && !channel) {
    return (
      <div className="lst-page" data-testid="live-studio">
        <Link className="lst-crumb" to="/admin/live-channels">
          <span className="material-symbols-outlined" aria-hidden="true">
            arrow_back
          </span>
          Live
        </Link>
        <p className="lst-error" role="alert">
          {error}
        </p>
      </div>
    );
  }
  if (!channel) {
    return (
      <div className="lst-page" data-testid="live-studio-loading" aria-busy="true">
        <p className="lst-mut">Opening the Studio…</p>
      </div>
    );
  }

  const value: StudioContextValue = { channel, reload, save, setDraft, draft };
  const known = STUDIO_TABS.some((t) => t.id === tab);
  const activeTab = (known ? tab : "pool") as StudioTabId;
  const sources = channel.sources.length;

  async function toggleOnAir(on: boolean) {
    await save(() => patchStudioChannel(channel!.id, { enabled: on }));
  }

  async function rebuild() {
    try {
      await rebuildStudioChannel(channel!.id);
      toast({ text: `Rebuilding ${channel!.name}.`, tone: "success" });
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    }
    await reload();
  }

  return (
    <StudioContext.Provider value={value}>
      <div className="lst-page" data-testid="live-studio">
        <div className="lst-main">
          <Link className="lst-crumb" to="/admin/live-channels" data-testid="lst-back">
            <span className="material-symbols-outlined" aria-hidden="true">
              arrow_back
            </span>
            Live
          </Link>
          <div className="lst-top">
            <StudioLogo channel={channel} />
            <div className="lst-title">
              <h1 className="lst-name">{channel.name}</h1>
              <div className="lst-num" data-testid="lst-num">
                CH {channel.number} · {sources} {sources === 1 ? "source" : "sources"}
                {channel.programme_until_ms
                  ? ` · built to ${shortDate(channel.programme_until_ms)}`
                  : ""}
              </div>
            </div>
            <div className="lst-top-end">
              <span
                className={`lst-save lst-save--${shownState}`}
                data-testid="lst-save"
                aria-live="polite"
              >
                {shownState === "saved" ? (
                  <>
                    <span className="material-symbols-outlined" aria-hidden="true">
                      check_circle
                    </span>
                    Saved
                  </>
                ) : shownState === "saving" ? (
                  "Saving…"
                ) : shownState === "draft" ? (
                  "Draft"
                ) : (
                  "Not saved"
                )}
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-md lst-rebuild"
                data-testid="lst-rebuild"
                disabled={rebuilding}
                onClick={() => void rebuild()}
              >
                <span className="material-symbols-outlined" aria-hidden="true">
                  refresh
                </span>
                {rebuilding ? "Rebuilding…" : "Rebuild"}
              </button>
              <label className="settings-switch lst-onair">
                <span className="lst-onair-label">On air</span>
                <input
                  type="checkbox"
                  role="switch"
                  checked={channel.enabled}
                  aria-label="On air"
                  data-testid="lst-onair"
                  onChange={(e) => void toggleOnAir(e.target.checked)}
                />
                <span className="settings-switch-track" aria-hidden="true" />
              </label>
            </div>
          </div>
          <nav className="lst-tabs" aria-label="Studio">
            {STUDIO_TABS.map((t) => (
              <NavLink
                key={t.id}
                to={studioPath(channel.id, t.id)}
                className={() => `lst-tab${activeTab === t.id ? " is-on" : ""}`}
                aria-current={activeTab === t.id ? "page" : undefined}
                data-testid={`lst-tab-${t.id}`}
                replace
              >
                {t.label}
              </NavLink>
            ))}
          </nav>
          <div className="lst-body" data-testid={`lst-body-${activeTab}`}>
            {activeTab === "pool" ? <StudioPool /> : null}
            {activeTab === "schedule" ? <StudioSchedule /> : null}
            {activeTab === "programme" ? <StudioProgramme /> : null}
            {activeTab === "look" ? <StudioLook /> : null}
          </div>
        </div>
        <StudioPreview />
      </div>
      {!known && tab ? (
        <RedirectToPool onGo={() => navigate(studioPath(channel.id, "pool"), { replace: true })} />
      ) : null}
    </StudioContext.Provider>
  );
}

function RedirectToPool({ onGo }: { onGo: () => void }) {
  useEffect(() => {
    onGo();
  }, [onGo]);
  return null;
}
