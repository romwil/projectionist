import { useEffect, useState } from "react";
import { getAheadOfTimeCopies } from "../../../api/client";
import AdminStatusStrip from "../../../components/admin/AdminStatusStrip";
import CopiesAhead from "../../../components/settings/CopiesAhead";
import SettingsPageHeader from "../../../components/settings/SettingsPageHeader";

/** Watching → Copies made ahead: overnight copies, disk budget, saved copies. */
export default function WatchingCopiesPage() {
  const [line, setLine] = useState("Checking copies made ahead.");

  useEffect(() => {
    let live = true;
    getAheadOfTimeCopies()
      .then((payload) => {
        if (!live) return;
        const overnight = Boolean((payload as { overnight?: boolean })?.overnight);
        const budget = Number((payload as { budget_bytes?: number })?.budget_bytes) || 0;
        const gib = budget / (1024 * 1024 * 1024);
        const budgetWords = gib >= 0.1 ? `${gib.toFixed(0)} GiB` : "the saved budget";
        setLine(
          overnight
            ? `Overnight copies are on. Disk budget ${budgetWords}.`
            : `Overnight copies are off. Disk budget ${budgetWords}.`,
        );
      })
      .catch(() => {
        if (live) setLine("Couldn’t read copies made ahead.");
      });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="settings-stack" data-testid="household-copies-page">
      <SettingsPageHeader title="Copies made ahead" testId="household-copies-header">
        Ready-to-play copies kept beside the originals. Making a copy does not start while you watch.
      </SettingsPageHeader>
      <AdminStatusStrip testId="watching-copies-status">{line}</AdminStatusStrip>
      <section className="olp-card" id="copies" data-testid="household-copies">
        <CopiesAhead />
      </section>
    </div>
  );
}
