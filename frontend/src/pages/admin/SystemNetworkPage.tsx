import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getFeatures, getSettings, putPublicBaseUrl } from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import ProxyInFront from "../../components/settings/ProxyInFront";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";

/** System → Network: away address, proxy, and the lobby port the host sets. */
export default function SystemNetworkPage() {
  const [awayAddress, setAwayAddress] = useState("");
  const [lobbyPort, setLobbyPort] = useState("8791");
  const [awaySaving, setAwaySaving] = useState(false);
  const [status, setStatus] = useState<{ type: string; message: string } | null>(null);

  useEffect(() => {
    let live = true;
    getFeatures()
      .then((features) => {
        if (!live) return;
        setAwayAddress(String(features?.addresses?.away || ""));
      })
      .catch(() => {
        if (live) setAwayAddress("");
      });
    getSettings()
      .then((data) => {
        if (!live) return;
        const port = Number(data?.theater?.host_port);
        setLobbyPort(Number.isFinite(port) && port > 0 ? String(port) : "8791");
      })
      .catch(() => {
        if (live) setLobbyPort("8791");
      });
    return () => {
      live = false;
    };
  }, []);

  const line = awayAddress.trim()
    ? "An away address is saved for watching outside the house."
    : "No away address is saved. Watching outside the house needs one.";

  return (
    <div className="settings-stack" data-testid="system-network">
      <SettingsPageHeader title="Network" testId="system-network-header">
        How people reach Projectionist from away, which proxy passes visitors on, and the lobby port.
      </SettingsPageHeader>
      <AdminStatusStrip testId="system-network-status">{line}</AdminStatusStrip>
      {status ? (
        <p
          className={`status ${status.type === "error" ? "status-error" : ""}`}
          data-testid="system-network-save-status"
        >
          {status.message}
        </p>
      ) : null}

      <section className="olp-card" data-testid="system-network-card">
        <div className="olp-row" id="away-address" data-testid="household-away">
          <div className="olp-row-copy">
            <label className="olp-row-title" htmlFor="away-address-input">
              Away address
            </label>
            <p className="olp-row-desc">Used when someone watches outside the house.</p>
          </div>
          <div className="olp-away-control">
            <input
              id="away-address-input"
              type="url"
              aria-label="Away address"
              data-testid="away-address"
              className="olp-inp olp-inp-mono"
              value={awayAddress}
              placeholder="https://your-household"
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => setAwayAddress(event.target.value)}
            />
            <button
              type="button"
              className="ghost"
              data-testid="away-address-save"
              disabled={awaySaving}
              onClick={async () => {
                setAwaySaving(true);
                try {
                  const saved = await putPublicBaseUrl(awayAddress.trim());
                  setAwayAddress(String(saved?.public_base_url || ""));
                  setStatus({ type: "ok", message: "Saved the away address." });
                } catch (error) {
                  setStatus({
                    type: "error",
                    message:
                      (error as { message?: string })?.message ||
                      "Could not save the away address.",
                  });
                } finally {
                  setAwaySaving(false);
                }
              }}
            >
              {awaySaving ? "Saving…" : "Save"}
            </button>
          </div>
        </div>

        <ProxyInFront onStatus={setStatus} />

        <div className="olp-row" data-testid="system-network-lobby-port">
          <div className="olp-row-copy">
            <p className="olp-row-title">Lobby port</p>
            <p className="olp-row-desc">
              The wall screen is served on this LAN port. The host sets it with{" "}
              <code>PROJECTIONIST_THEATER_PORT</code>. Other lobby choices live on{" "}
              <Link to="/admin/live/lobby">Live &amp; Lobby → Lobby</Link>.
            </p>
          </div>
          <div className="olp-row-actions">
            <input
              type="text"
              readOnly
              aria-label="Lobby port"
              data-testid="lobby-port"
              className="olp-inp olp-inp-mono"
              value={lobbyPort}
            />
          </div>
        </div>
      </section>
    </div>
  );
}
