import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import { getOwnerOpsOverview, setOwnerChecklistMark } from "../api/client";
import {
  checklistProgress,
  formatLastProbe,
  secretStateCopy,
  summarizeNeedsAttention,
} from "../lib/ownerOps.js";
import "./OwnerOpsOverview.css";
import Button from "./Button";

type OwnerOpsOverviewProps = {
  onOpenWizard?: () => void;
  /** Rendered between Needs attention and the Monday pass (the at-a-glance tiles). */
  children?: ReactNode;
};

/**
 * Admin Overview stewardship surface. One Needs attention list rolls up
 * secrets, failed tasks, setup gaps, and this week's check-up.
 * State lives on the server (SQLite), so it survives reloads and devices.
 *
 * VIS-013 — one gold primary per action group: Needs attention rows use
 * secondary links only; Setup and Secrets use secondary actions.
 */
export default function OwnerOpsOverview({ onOpenWizard, children }: OwnerOpsOverviewProps) {
  const [data, setData] = useState<any | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      setData(await getOwnerOpsOverview());
      setError("");
    } catch (err) {
      setError((err as { message?: string })?.message || "Couldn't load Needs attention.");
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    getOwnerOpsOverview()
      .then((next) => {
        if (cancelled) return;
        setData(next);
        setError("");
      })
      .catch((err) => {
        if (!cancelled) setError((err as { message?: string })?.message || "Couldn't load Needs attention.");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const { hash } = useLocation();
  const loaded = Boolean(data);
  useEffect(() => {
    const id = hash.replace(/^#/, "");
    if (!loaded || !id) return;
    document.getElementById(id)?.scrollIntoView({ block: "start" });
  }, [hash, loaded]);

  async function act(key: string, fn: () => Promise<unknown>, message = "") {
    if (busy) return;
    setBusy(key);
    setNotice("");
    try {
      await fn();
      if (message) setNotice(message);
      await load();
    } catch (err) {
      setNotice((err as { message?: string })?.message || "That didn't work. Try again.");
    } finally {
      setBusy("");
    }
  }

  const attention = summarizeNeedsAttention(data?.needs_attention);
  const setup = data?.setup;
  const secrets = data?.secrets;
  const progress = checklistProgress(setup?.items);

  return (
    <>
      <section
        className={`config-section owner-ops-attention tone-${attention.tone}`}
        data-testid="owner-needs-attention"
        aria-labelledby="owner-needs-attention-title"
      >
        <h2 id="owner-needs-attention-title">{data ? attention.headline : "Needs attention"}</h2>
        {error ? (
          <p className="wizard-note" role="status" data-testid="owner-ops-error">
            {error}
          </p>
        ) : !data ? (
          <p className="wizard-note">Checking the household…</p>
        ) : attention.count ? (
          <ul className="owner-ops-list" data-testid="owner-needs-attention-list">
            {attention.items.map((item: any) => (
              <li key={item.id} className={`owner-ops-row severity-${item.severity}`} data-testid={`needs-attention-${item.id}`}>
                <div className="owner-ops-row-text">
                  <span className="owner-ops-row-title">{item.title}</span>
                  <span className="owner-ops-row-detail">{item.detail}</span>
                </div>
                <Link
                  className="btn btn-secondary btn-sm owner-ops-open"
                  to={item.to}
                  data-testid={`needs-attention-open-${item.id}`}
                  aria-label={`Open: ${item.title}`}
                >
                  Open
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="wizard-note">Keys read, tasks ran, and this week&apos;s pass is done.</p>
        )}
      </section>

      {children}

      {notice ? (
        <p className="wizard-note" role="status" data-testid="owner-ops-notice">
          {notice}
        </p>
      ) : null}

      <p className="wizard-note" data-testid="overview-weekly-checkup-link">
        This week&apos;s check-up lives on{" "}
        <Link to="/admin/system/health#monday-pass">System → Health</Link>.
      </p>

      {setup ? (
        <section className="config-section owner-ops-setup" id="setup-checklist" data-testid="stewardship-checklist">
          <div className="owner-ops-head">
            <div>
              <h2>Setup &amp; stewardship</h2>
              <p className="wizard-note">
                Do these in any order. Rows tick when the server can see the work is done. Skip what
                your household doesn&apos;t need; you can bring a row back anytime.
              </p>
            </div>
            <p className="owner-ops-stamp" data-testid="stewardship-progress">
              {progress.done} of {progress.total} done
              {progress.skipped ? ` · ${progress.skipped} skipped` : ""}
            </p>
          </div>
          <ul className="owner-ops-list">
            {(setup.items || []).map((item: any) => (
              <li key={item.id} className={`owner-ops-row status-${item.status}`} data-testid={`setup-item-${item.id}`}>
                <span className="material-symbols-outlined owner-ops-check" aria-hidden="true">
                  {item.status === "done" ? "check_circle" : item.status === "skipped" ? "do_not_disturb_on" : "radio_button_unchecked"}
                </span>
                <div className="owner-ops-row-text">
                  <span className="owner-ops-row-title">
                    <Link to={item.to}>{item.label}</Link>
                    {item.optional ? <span className="owner-ops-optional">Optional</span> : null}
                  </span>
                  <span className="owner-ops-row-detail">{item.detail}</span>
                </div>
                <span className="owner-ops-chip">
                  {item.status === "done" ? "Done" : item.status === "skipped" ? "Skipped" : "To do"}
                </span>
                <div className="owner-ops-row-actions">
                  {item.status === "pending" ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid={`setup-item-skip-${item.id}`}
                      disabled={Boolean(busy)}
                      onClick={() => act(item.id, () => setOwnerChecklistMark("setup", item.id, "skipped"))}
                    >
                      Skip
                    </Button>
                  ) : item.status === "skipped" ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      data-testid={`setup-item-restore-${item.id}`}
                      disabled={Boolean(busy)}
                      onClick={() => act(item.id, () => setOwnerChecklistMark("setup", item.id, "pending"))}
                    >
                      Restore
                    </Button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
          {onOpenWizard ? (
            <div className="config-actions">
              <Button variant="secondary" data-testid="rerun-wizard" onClick={onOpenWizard}>
                Open the first-run wizard
              </Button>
            </div>
          ) : null}
        </section>
      ) : null}

      {secrets ? (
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
          <div className="config-actions">
            <Link to="/admin/system/connections" className="btn btn-secondary" data-testid="secrets-open-connections">
              Open Connections to test
            </Link>
          </div>
        </section>
      ) : null}
    </>
  );
}
