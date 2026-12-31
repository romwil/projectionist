import AdminStatusStrip from "../../../components/admin/AdminStatusStrip";
import PlayabilityCheckTitle from "../../../components/admin/PlayabilityCheckTitle";
import PlayabilityReport from "../../../components/settings/PlayabilityReport";
import SettingsPageHeader from "../../../components/settings/SettingsPageHeader";

/** Watching → Playability: the library report. Opening Admin does not start it. */
export default function WatchingPlayabilityPage() {
  return (
    <div className="settings-stack" data-testid="household-playability-page">
      <SettingsPageHeader title="Playability" testId="household-playability-header">
        How the library would play on this server, without changing the next Play.
      </SettingsPageHeader>
      <AdminStatusStrip testId="watching-playability-status">
        The report stays closed until you refresh it. Opening this page does not scan the library.
      </AdminStatusStrip>
      <PlayabilityCheckTitle />
      <section className="olp-card" id="playability" data-testid="household-playability">
        <PlayabilityReport />
      </section>
    </div>
  );
}
