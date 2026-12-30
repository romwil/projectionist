import { useEffect, useState } from "react";
import { getSettings, saveSettings } from "../../api/client";

type SettingsBag = {
  features?: {
    multi_user_enabled?: boolean;
    agent_may_mutate_personal_data?: boolean;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

/** Whether chat may change a member’s lists, reviews, and memory. One home, on Curators. */
export default function CuratorChatTools() {
  const [settings, setSettings] = useState<SettingsBag | null>(null);
  const [status, setStatus] = useState("");

  useEffect(() => {
    let live = true;
    getSettings()
      .then((payload) => {
        if (live) setSettings((payload || {}) as SettingsBag);
      })
      .catch(() => {
        if (live) setSettings({});
      });
    return () => {
      live = false;
    };
  }, []);

  if (!settings?.features?.multi_user_enabled) return null;
  const allowed = Boolean(settings.features?.agent_may_mutate_personal_data);

  async function toggle() {
    if (!settings) return;
    const nextValue = !allowed;
    const next = {
      ...settings,
      features: { ...(settings.features || {}), agent_may_mutate_personal_data: nextValue },
    };
    setSettings(next);
    try {
      const saved = (await saveSettings(next as never)) as SettingsBag;
      if (saved && typeof saved === "object") setSettings({ ...next, ...saved });
      setStatus(
        nextValue
          ? "Chat may change a member’s lists, reviews, and memory."
          : "Chat may not change a member’s personal data.",
      );
    } catch (error) {
      setStatus((error as { message?: string })?.message || "Couldn’t save chat tools.");
    }
  }

  return (
    <section className="olp-card" data-testid="curator-chat-tools">
      <p className="olp-ch">What chat may change</p>
      <div className="olp-row">
        <div className="olp-row-copy">
          <p className="olp-row-title">Let chat change a member’s lists and reviews</p>
          <p className="olp-row-desc">
            Off by default. Adding titles through Sonarr, Radarr, or Seerr still asks first.
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={allowed}
          aria-label="Let chat change a member’s lists and reviews"
          data-testid="agent-may-mutate-personal-data-toggle"
          className={`kit-switch ${allowed ? "is-on" : ""}`}
          onClick={() => void toggle()}
        />
      </div>
      {status ? (
        <p className="status" data-testid="curator-chat-tools-status">
          {status}
        </p>
      ) : null}
    </section>
  );
}
