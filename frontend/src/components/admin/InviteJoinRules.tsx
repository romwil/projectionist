import { useEffect, useState } from "react";
import { getSettings, saveSettings } from "../../api/client";

type SettingsBag = {
  features?: {
    invite_only?: boolean;
    open_auto_provision?: boolean;
    [key: string]: unknown;
  };
  [key: string]: unknown;
};

/** Who may join: invite-only and open auto-provision. One home, on Invites & requests. */
export default function InviteJoinRules() {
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

  async function saveFeatures(patch: Record<string, boolean>, message: string) {
    if (!settings) return;
    const next = {
      ...settings,
      features: { ...(settings.features || {}), ...patch },
    };
    setSettings(next);
    try {
      const saved = (await saveSettings(next as never)) as SettingsBag;
      if (saved && typeof saved === "object") setSettings({ ...next, ...saved });
      setStatus(message);
    } catch (error) {
      setStatus((error as { message?: string })?.message || "Couldn’t save who may join.");
    }
  }

  if (!settings) return null;
  const inviteOnly = settings.features?.invite_only !== false;
  const openJoin = Boolean(settings.features?.open_auto_provision);

  return (
    <section className="ay-card" data-testid="invite-join-rules">
      <p className="ay-ch">Who may join</p>
      <div className="ay-row">
        <div className="ay-row-copy">
          <p className="ay-row-title">Require an invite</p>
          <p className="ay-row-desc">New people need a join link. This is the default.</p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={inviteOnly}
          aria-label="Require an invite"
          data-testid="invite-only-toggle"
          className={`kit-switch ${inviteOnly ? "is-on" : ""}`}
          onClick={() =>
            void saveFeatures(
              { invite_only: !inviteOnly },
              !inviteOnly ? "Invite-only join is on." : "Invite-only join is off.",
            )
          }
        />
      </div>
      <div className="ay-row">
        <div className="ay-row-copy">
          <p className="ay-row-title">Let anyone who can sign in join</p>
          <p className="ay-row-desc">
            Off unless you want every reachable Plex or SSO identity to become a member without an
            invite.
          </p>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={openJoin}
          aria-label="Let anyone who can sign in join"
          data-testid="open-auto-provision-toggle"
          className={`kit-switch ${openJoin ? "is-on" : ""}`}
          onClick={() =>
            void saveFeatures(
              { open_auto_provision: !openJoin },
              !openJoin ? "Anyone who can sign in may join." : "Open join is off.",
            )
          }
        />
      </div>
      {status ? (
        <p className="status" data-testid="invite-join-rules-status">
          {status}
        </p>
      ) : null}
    </section>
  );
}
