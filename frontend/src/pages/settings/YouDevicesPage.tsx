import AppleTvPage from "./AppleTvPage";
import RoomsPage from "./RoomsPage";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";

/** Sign-in & devices: Apple TVs and rooms. Brief 48 adds how you sign in and browsers. */
export default function YouDevicesPage() {
  return (
    <div className="settings-stack" data-testid="settings-devices">
      <SettingsPageHeader title="Sign-in & devices" testId="settings-devices-header">
        Apple TVs you have paired, and the rooms you can join from this household.
      </SettingsPageHeader>
      <AppleTvPage />
      <RoomsPage />
    </div>
  );
}
