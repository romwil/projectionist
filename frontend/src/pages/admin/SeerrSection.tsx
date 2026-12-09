import InlineAlert from "../../components/InlineAlert";
import SettingsToggle from "../../components/settings/SettingsToggle";
import StatusPill from "../../components/kit/StatusPill";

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
              Route household requests through Overseerr or Jellyseerr instead of direct Radarr/Sonarr.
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
              label="Route household requests through Seerr"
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

      <div className="lls-card" data-testid="seerr-requests-card">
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
              label="Match Plex users to Seerr accounts automatically on sign-in"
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
              label="Require a linked Seerr account before submitting a request"
              testId="seerr-require-linked-user"
            />
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Who can request</p>
            <p className="lls-row-desc">Members below this see &ldquo;ask the owner&rdquo;.</p>
          </div>
          <div className="lls-row-actions">
            <div className="lls-ptabs" aria-disabled="true">
              <span className="lls-ptab">Owner</span>
              <span className="lls-ptab is-on">Adults</span>
              <span className="lls-ptab">Everyone</span>
            </div>
            <span className="lls-coming-soon">Coming soon</span>
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Approve automatically</p>
            <p className="lls-row-desc">Send straight to Sonarr or Radarr without holding.</p>
          </div>
          <div className="lls-row-actions">
            <span className="lls-coming-soon">Coming soon</span>
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Youth requests</p>
            <p className="lls-row-desc">Always hold for an adult to approve.</p>
          </div>
          <div className="lls-row-actions">
            <span className="lls-coming-soon">Coming soon</span>
          </div>
        </div>

        <div className="lls-row">
          <div className="lls-row-copy">
            <p className="lls-row-title">Monthly limit per member</p>
            <p className="lls-row-desc">Cap requests per household account each month.</p>
          </div>
          <div className="lls-row-actions">
            <span className="lls-coming-soon">Coming soon</span>
          </div>
        </div>
      </div>
    </section>
  );
}
