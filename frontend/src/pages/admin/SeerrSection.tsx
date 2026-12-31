import { useEffect, useState } from "react";
import InlineAlert from "../../components/InlineAlert";
import SettingsToggle from "../../components/settings/SettingsToggle";
import StatusPill from "../../components/kit/StatusPill";
import { answerHeldRequest, listHeldRequests } from "../../api/client";

type SeerrSectionProps = { [key: string]: any };

export default function SeerrSection({
  settings,
  persistSettings,
  updateFeatureFlags,
  updateSeerrSettings,
  testing,
  testResults,
  certifications,
  runTest,
  actionAlert,
  setActionFeedback,
  CertifiedBadge,
  renderSeerrSecretInput,
}: SeerrSectionProps) {
  const seerrEnabled = Boolean(settings.features?.seerr_enabled);
  const certified = Boolean(certifications?.seerr);
  const testResult = testResults?.seerr;
  const adults = settings.requests?.adults === "hold" ? "hold" : "direct";
  const monthlyLimit = [0, 5, 10, 20].includes(Number(settings.requests?.monthly_limit))
    ? Number(settings.requests?.monthly_limit)
    : 0;
  const youthRule = settings.requests?.youth === "within_limit" ? "within_limit" : "hold";
  const [held, setHeld] = useState<Array<Record<string, unknown>>>([]);
  const [heldError, setHeldError] = useState("");

  useEffect(() => {
    let cancelled = false;
    listHeldRequests()
      .then((payload) => {
        if (!cancelled) setHeld(Array.isArray(payload?.held) ? payload.held : []);
      })
      .catch(() => {
        if (!cancelled) setHeld([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function updateRequestRules(patch: Record<string, unknown>) {
    const next = {
      adults,
      monthly_limit: monthlyLimit,
      youth: youthRule,
      ...patch,
    };
    persistSettings?.({
      ...settings,
      requests: next,
    });
  }

  async function answerHeld(id: string, decision: "send" | "decline") {
    setHeldError("");
    try {
      await answerHeldRequest(id, decision);
      const payload = await listHeldRequests();
      setHeld(Array.isArray(payload?.held) ? payload.held : []);
    } catch (err) {
      setHeldError((err as { message?: string })?.message || "Could not answer that request.");
    }
  }

  return (
    <section data-testid="seerr-settings">
      {actionAlert?.area === "seerr" ? (
        <InlineAlert
          type={actionAlert.type}
          message={actionAlert.message}
          onDismiss={() => setActionFeedback?.("")}
        />
      ) : null}

      <div className="lls-card lls-card-mb" data-testid="seerr-server-card">
        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Enable Seerr requests</p>
            <p className="lls-row-desc">
              Route household requests through Overseerr or Jellyseerr instead of direct
              Radarr/Sonarr.
            </p>
          </div>
          <div className="lls-row-actions">
            <SettingsToggle
              checked={seerrEnabled}
              onChange={(checked: boolean) => {
                updateFeatureFlags({ seerr_enabled: checked });
                persistSettings?.({
                  ...settings,
                  features: { ...(settings.features || {}), seerr_enabled: checked },
                });
              }}
              label="Enable Seerr requests"
              hideLabel
              testId="seerr-enabled-toggle"
            />
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Seerr server</p>
            <p className="lls-row-desc">Overseerr or Jellyseerr; optional.</p>
          </div>
          <div className="lls-row-actions">
            <input
              type="text"
              className="lls-inp lls-inp-mono"
              data-testid="seerr-url"
              value={settings.seerr?.url || ""}
              onChange={(e) => updateSeerrSettings({ url: e.target.value })}
              placeholder="http://localhost:5055"
              disabled={testing === "seerr"}
            />
            {certified ? (
              <StatusPill tone="ok">Connected</StatusPill>
            ) : CertifiedBadge ? (
              <CertifiedBadge
                certified={certified}
                testing={testing === "seerr"}
                serviceId="seerr"
              />
            ) : null}
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">API key</p>
            <p className="lls-row-desc">Stored encrypted. Seerr Settings → General → API Key.</p>
          </div>
          <div className="lls-row-actions lls-secret-slot">
            {renderSeerrSecretInput?.({ disabled: testing === "seerr" })}
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Test</p>
            <p className="lls-row-desc">
              {testResult?.message || "Verify the Seerr URL and API key."}
            </p>
          </div>
          <div className="lls-row-actions">
            <button
              type="button"
              className="ghost"
              disabled={testing === "seerr"}
              data-testid="verify-seerr"
              onClick={() => runTest?.("seerr")}
            >
              {testing === "seerr" ? "Testing…" : "Test now"}
            </button>
          </div>
        </div>
      </div>

      <div className="lls-card lls-card-mb" data-testid="seerr-requests-card">
        <h3 className="lls-ch">Requests</h3>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Match Plex users automatically</p>
            <p className="lls-row-desc">
              Link each signed-in household member to their Seerr account on login.
            </p>
          </div>
          <div className="lls-row-actions">
            <SettingsToggle
              checked={settings.seerr?.link_on_login !== false}
              onChange={(checked: boolean) => updateSeerrSettings({ link_on_login: checked })}
              label="Match Plex users automatically"
              hideLabel
              testId="seerr-link-on-login"
            />
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Require a linked Seerr account</p>
            <p className="lls-row-desc">
              Block member requests if their Projectionist profile isn&rsquo;t linked to Seerr.
            </p>
          </div>
          <div className="lls-row-actions">
            <SettingsToggle
              checked={Boolean(settings.seerr?.require_linked_user_for_requests)}
              onChange={(checked: boolean) =>
                updateSeerrSettings({ require_linked_user_for_requests: checked })
              }
              label="Require a linked Seerr account"
              hideLabel
              testId="seerr-require-linked-user"
            />
          </div>
        </div>
      </div>

      <div className="lls-card lls-card-mb" data-testid="request-rules-card">
        <h3 className="lls-ch">Request rules</h3>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Adults&rsquo; requests</p>
            <p className="lls-row-desc">Straight to Seerr, or wait for you.</p>
          </div>
          <div className="lls-row-actions">
            <select
              className="lls-inp rr-select"
              data-testid="requests-adults"
              aria-label="Adults' requests"
              value={adults}
              onChange={(e) => updateRequestRules({ adults: e.target.value })}
            >
              <option value="direct">Straight to Seerr</option>
              <option value="hold">Wait for me</option>
            </select>
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Monthly limit per member</p>
            <p className="lls-row-desc">Resets on the 1st. Owners are never limited.</p>
          </div>
          <div className="lls-row-actions">
            <select
              className="lls-inp rr-select"
              data-testid="requests-monthly-limit"
              aria-label="Monthly limit per member"
              value={String(monthlyLimit)}
              onChange={(e) => updateRequestRules({ monthly_limit: Number(e.target.value) })}
            >
              <option value="0">None</option>
              <option value="5">5</option>
              <option value="10">10</option>
              <option value="20">20</option>
            </select>
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Youth requests</p>
            <p className="lls-row-desc">Always wait, or go through when the rating allows.</p>
          </div>
          <div className="lls-row-actions">
            <select
              className="lls-inp rr-select"
              data-testid="requests-youth"
              aria-label="Youth requests"
              value={youthRule}
              onChange={(e) => updateRequestRules({ youth: e.target.value })}
            >
              <option value="hold">Always wait for me</option>
              <option value="within_limit">Within their limit</option>
            </select>
          </div>
        </div>
      </div>

      <div className="lls-card" data-testid="held-requests-card">
        <h3 className="lls-ch">Waiting for you</h3>
        {heldError ? (
          <p className="rr-held-meta" role="alert">
            {heldError}
          </p>
        ) : null}
        {held.length === 0 ? (
          <p className="lls-row-desc">No requests are waiting.</p>
        ) : (
          <ul className="rr-held-list">
            {held.map((row) => {
              const id = String(row.id || "");
              return (
                <li key={id} className="rr-held-row" data-testid={`held-request-${id}`}>
                  <div className="rr-held-copy">
                    <p className="rr-held-title">{String(row.title || "A title")}</p>
                    <p className="rr-held-meta">
                      {[String(row.requester_name || "Someone"), String(row.count_line || "")]
                        .filter(Boolean)
                        .join(" · ")}
                    </p>
                  </div>
                  <div className="rr-held-actions">
                    <button
                      type="button"
                      className="ghost"
                      data-testid={`held-send-${id}`}
                      onClick={() => answerHeld(id, "send")}
                    >
                      Send to Seerr
                    </button>
                    <button
                      type="button"
                      className="ghost"
                      data-testid={`held-decline-${id}`}
                      onClick={() => answerHeld(id, "decline")}
                    >
                      Decline
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
