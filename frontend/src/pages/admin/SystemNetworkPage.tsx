import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  getFeatures,
  getNetworkExposure,
  getSettings,
  patchAntennaSettings,
  putPublicBaseUrl,
} from "../../api/client";
import AdminStatusStrip from "../../components/admin/AdminStatusStrip";
import ProxyInFront from "../../components/settings/ProxyInFront";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsToggle from "../../components/settings/SettingsToggle";

/** System → Network: away address, proxy, home-network ranges, and the lobby port. */
export default function SystemNetworkPage() {
  const [awayAddress, setAwayAddress] = useState("");
  const [lobbyPort, setLobbyPort] = useState("8791");
  const [awaySaving, setAwaySaving] = useState(false);
  const [lanDraft, setLanDraft] = useState("");
  const [allowPublic, setAllowPublic] = useState(false);
  const [status, setStatus] = useState<{ type: string; message: string } | null>(null);
  const [exposure, setExposure] = useState<Record<string, any> | null>(null);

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
    getNetworkExposure()
      .then((body) => {
        if (live) setExposure(body as Record<string, any>);
      })
      .catch(() => {
        if (live) setExposure(null);
      });
    getSettings()
      .then((data) => {
        if (!live) return;
        const port = Number(data?.theater?.host_port);
        setLobbyPort(Number.isFinite(port) && port > 0 ? String(port) : "8791");
        const cidrs = data?.live_ota?.lan_cidrs;
        setLanDraft(Array.isArray(cidrs) ? cidrs.join(", ") : "");
        setAllowPublic(Boolean(data?.live_ota?.allow_public_addresses));
      })
      .catch(() => {
        if (live) setLobbyPort("8791");
      });
    return () => {
      live = false;
    };
  }, []);

  async function refreshExposure() {
    try {
      const body = await getNetworkExposure();
      setExposure(body as Record<string, any>);
    } catch {
      setExposure(null);
    }
  }

  async function saveLiveOta(patch: Record<string, unknown>, message: string) {
    try {
      const saved = (await patchAntennaSettings(patch)) as {
        live_ota?: { lan_cidrs?: string[]; allow_public_addresses?: boolean };
      };
      const cidrs = saved?.live_ota?.lan_cidrs;
      if (Array.isArray(cidrs)) setLanDraft(cidrs.join(", "));
      if (typeof saved?.live_ota?.allow_public_addresses === "boolean") {
        setAllowPublic(saved.live_ota.allow_public_addresses);
      }
      setStatus({ type: "ok", message });
    } catch (error) {
      setStatus({
        type: "error",
        message: (error as { message?: string })?.message || "Could not save the network setting.",
      });
    }
  }

  const line = awayAddress.trim()
    ? "An away address is saved for watching outside the house."
    : "No away address is saved. Watching outside the house needs one.";

  return (
    <div className="settings-stack" data-testid="system-network">
      <SettingsPageHeader title="Network" testId="system-network-header">
        How people reach Projectionist from away, which ranges count as home, which proxy passes
        visitors on, and the lobby port.
      </SettingsPageHeader>
      <AdminStatusStrip testId="system-network-status">{line}</AdminStatusStrip>
      {exposure ? (
        <div className="network-exposure" data-testid="network-exposure">
          <section className="olp-card" data-testid="network-exposure-card">
            <h2>How exposed is this server?</h2>
            <ul className="network-exposure-list">
              <li>
                {exposure.https_from_outside
                  ? "HTTPS for visitors from outside"
                  : "HTTP from outside is refused once HTTPS is set"}
              </li>
              <li>{exposure.sign_in_on ? "Sign-in is on" : "Sign-in is off"}</li>
              <li>
                {exposure.owner_second_step
                  ? "Owner second step is on"
                  : "Owner second step is off"}
              </li>
              <li>
                {exposure.mcp_home_network_only
                  ? "Curator tools stay on the home network"
                  : "Curator tools can be reached from outside"}
              </li>
              <li>
                {exposure.no_docker_socket ? "No Docker socket" : "A Docker socket is present"}
              </li>
              <li>Links to films expire</li>
              <li>
                {exposure.web_sign_in_gated
                  ? "Web sign-in has a gate in front"
                  : "Couldn’t detect a gate in front"}
              </li>
              <li>Libraries are writable</li>
            </ul>
          </section>
          <section className="olp-card" data-testid="network-app-door">
            <h2>App door</h2>
            <p>
              Status: {exposure.app_door?.on ? "on" : "off"}.
              {exposure.app_door?.on
                ? " Only the apps, with a device key."
                : " Waiting for the app-door checks to pass; it turns on after that."}
            </p>
            <p>Only the apps, with a device key. No web pages, no sign-in, no cookies.</p>
            <p>
              Port <code>{String(exposure.app_door?.port || 8789)}</code>. Not on any tunnel.
            </p>
            <p>
              At home: <code>{exposure.addresses?.home || "not yet"}</code>
            </p>
            <p>
              Away, to sign in: <code>{exposure.addresses?.away || "not yet"}</code>
            </p>
            <p>
              Away, to browse and play: <code>{exposure.addresses?.app_away || "not yet"}</code>
            </p>
          </section>
        </div>
      ) : null}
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
                  await refreshExposure();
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

        <ProxyInFront
          onStatus={(next) => {
            setStatus(next);
            if (next?.type === "ok") void refreshExposure();
          }}
        />

        <div className="olp-row" data-testid="system-network-lan-cidrs">
          <div className="olp-row-copy">
            <label className="olp-row-title" htmlFor="lan-cidrs-input">
              Extra home-network ranges
            </label>
            <p className="olp-row-desc">
              Private addresses already count as home. Add ranges such as 192.168.1.0/24 when a VPN
              or extra LAN should count as home too. Antenna uses the same rule.
            </p>
          </div>
          <div className="olp-away-control">
            <input
              id="lan-cidrs-input"
              type="text"
              aria-label="Extra home-network ranges"
              data-testid="lan-cidrs"
              className="olp-inp olp-inp-mono"
              value={lanDraft}
              placeholder="192.168.1.0/24"
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => setLanDraft(event.target.value)}
              onBlur={() => {
                const next = lanDraft
                  .split(/[,\s]+/)
                  .map((part) => part.trim())
                  .filter(Boolean);
                void saveLiveOta({ lan_cidrs: next }, "Saved the home-network ranges.");
              }}
            />
          </div>
        </div>

        <div className="olp-row" data-testid="system-network-allow-public">
          <div className="olp-row-copy">
            <p className="olp-row-title">Allow a tuner outside the home network</p>
            <p className="olp-row-desc">
              Off by default. Turn it on only if a tuner sits on a public address you trust.
            </p>
          </div>
          <SettingsToggle
            checked={allowPublic}
            label="Allow a tuner outside the home network"
            hideLabel
            testId="allow-public-addresses"
            onChange={(next) =>
              void saveLiveOta(
                { allow_public_addresses: next },
                next
                  ? "Tuners on a public address can be adopted."
                  : "Tuners must be on the home network.",
              )
            }
          />
        </div>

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
