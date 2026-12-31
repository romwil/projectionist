import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { getOwnerOpsOverview, setOwnerChecklistMark } from "../../api/client";
import Button from "../../components/Button";
import { checklistProgress } from "../../lib/ownerOps.js";
import "../../components/OwnerOpsOverview.css";

/** Setup & stewardship. Lives on System → Health. */
export default function SetupChecklist() {
  const [setup, setSetup] = useState<any | null>(null);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState("");
  const { hash } = useLocation();

  const load = useCallback(async () => {
    const data = await getOwnerOpsOverview();
    setSetup((data as { setup?: unknown }).setup || null);
  }, []);

  useEffect(() => {
    let cancelled = false;
    getOwnerOpsOverview()
      .then((data) => {
        if (!cancelled) setSetup((data as { setup?: unknown }).setup || null);
      })
      .catch(() => {
        if (!cancelled) setSetup(null);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const id = hash.replace(/^#/, "");
    if (!setup || !id) return;
    document.getElementById(id)?.scrollIntoView({ block: "start" });
  }, [hash, setup]);

  async function act(itemId: string, status: string) {
    if (busy) return;
    setBusy(itemId);
    setNotice("");
    try {
      await setOwnerChecklistMark("setup", itemId, status);
      await load();
    } catch (err) {
      setNotice((err as { message?: string })?.message || "That didn't work. Try again.");
    } finally {
      setBusy("");
    }
  }

  if (!setup) return null;
  const progress = checklistProgress(setup.items);

  return (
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
      {notice ? (
        <p className="wizard-note" role="status" data-testid="owner-ops-notice">
          {notice}
        </p>
      ) : null}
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
                  onClick={() => act(item.id, "skipped")}
                >
                  Skip
                </Button>
              ) : item.status === "skipped" ? (
                <Button
                  variant="secondary"
                  size="sm"
                  data-testid={`setup-item-restore-${item.id}`}
                  disabled={Boolean(busy)}
                  onClick={() => act(item.id, "pending")}
                >
                  Restore
                </Button>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
      <div className="config-actions">
        <Link to="/admin/home?wizard=1" className="btn btn-secondary" data-testid="rerun-wizard">
          Open the first-run wizard
        </Link>
      </div>
    </section>
  );
}
