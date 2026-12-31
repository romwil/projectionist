import { useEffect, useState } from "react";
import { getOwnerOpsOverview } from "../../api/client";
import { formatLastProbe, secretStateCopy } from "../../lib/ownerOps.js";
import "../OwnerOpsOverview.css";

/** Secrets card: whether saved keys can be read. Lives on System → Connections. */
export default function SecretsConnectionsCard() {
  const [secrets, setSecrets] = useState<any | null>(null);

  useEffect(() => {
    let cancelled = false;
    getOwnerOpsOverview()
      .then((data) => {
        if (!cancelled) setSecrets((data as { secrets?: unknown }).secrets || null);
      })
      .catch(() => {
        if (!cancelled) setSecrets(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!secrets) return null;

  return (
    <section
      className={`config-section owner-ops-secrets tone-${secrets.status}`}
      id="secrets-connections"
      data-testid="secrets-connections-card"
    >
      <h2>Secrets &amp; connections</h2>
      <p className="wizard-note" data-testid="secrets-key-line">
        {secrets.unreadable_fields?.length
          ? `${secrets.unreadable_fields.length} saved key${secrets.unreadable_fields.length === 1 ? "" : "s"} can't be read with the current secrets key. That usually means the key changed after a restore.`
          : secrets.key_source === "dedicated"
            ? "Saved keys read cleanly with your dedicated secrets key. Keep that key with your backups."
            : "Saved keys read cleanly. They're locked with a key derived from this server's session secret, so a restore needs that secret too. A dedicated PROJECTIONIST_SECRETS_KEY is safer."}
      </p>
      <ul className="owner-ops-list owner-ops-services">
        {(secrets.services || []).map((service: any) => {
          const copy = secretStateCopy(service.state);
          return (
            <li key={service.id} className={`owner-ops-row tone-${copy.tone}`} data-testid={`secrets-service-${service.id}`}>
              <span className="owner-ops-row-title">{service.label}</span>
              <span className={`owner-ops-chip tone-${copy.tone}`} data-testid={`secrets-service-state-${service.id}`}>
                {copy.label}
              </span>
              <span className="owner-ops-row-detail">{formatLastProbe(service.last_tested_at)}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
