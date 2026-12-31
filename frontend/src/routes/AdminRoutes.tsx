import { Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import ConfigPage from "../pages/ConfigPage";
import ScheduledTasksPage from "../pages/ScheduledTasksPage";
import AdminLayout from "../layouts/AdminLayout";
import LiveStudioPage from "../pages/admin/liveStudio/LiveStudioPage";
import HealthPage from "../pages/HealthPage";
import YouthReviewPage from "../pages/YouthReviewPage";
import MailSettingsPage from "../pages/MailSettingsPage";
import LettersOwnerAlertsPage from "../pages/admin/LettersOwnerAlertsPage";
import LobbyDisplayPage from "../pages/LobbyDisplayPage";
import NewslettersPage from "../pages/NewslettersPage";
import AccessRequestsPage from "../pages/AccessRequestsPage";
import LogsPage from "../pages/LogsPage";
import HolidaysPage from "../pages/HolidaysPage";
import WatchingHowItPlaysPage from "../pages/admin/watching/WatchingHowItPlaysPage";
import WatchingBeforeFilmPage from "../pages/admin/watching/WatchingBeforeFilmPage";
import WatchingCopiesPage from "../pages/admin/watching/WatchingCopiesPage";
import WatchingPlayabilityPage from "../pages/admin/watching/WatchingPlayabilityPage";
import SystemNetworkPage from "../pages/admin/SystemNetworkPage";
import AdminMessagesPage from "../pages/admin/AdminMessagesPage";
import AdminYearInReviewPage from "../pages/admin/AdminYearInReviewPage";
import { playbackLegacyDestination } from "../lib/playbackLegacyRedirect";
import { libraryLegacyDestination } from "../lib/libraryLegacyRedirect";
import "../styles-admin.css";

function AdminRedirect({ to }: { to: string }) {
  const location = useLocation();
  const dest = to.includes("?")
    ? `${to}${location.hash || ""}`
    : `${to}${location.search || ""}${location.hash || ""}`;
  return <Navigate to={dest} replace />;
}

function LegacyPlaybackRedirect() {
  const location = useLocation();
  const dest = playbackLegacyDestination(location.hash);
  const to = dest.includes("#") ? dest : `${dest}${location.search || ""}`;
  return <Navigate to={to} replace />;
}

function LegacyLibrariesRedirect() {
  const location = useLocation();
  const dest = libraryLegacyDestination(location.hash);
  return <Navigate to={`${dest}${location.search || ""}`} replace />;
}

function LegacyStudioRedirect() {
  const { channelId, tab } = useParams();
  const location = useLocation();
  const suffix = tab ? `/${tab}` : "";
  return (
    <Navigate
      to={`/admin/live/channels/studio/${channelId}${suffix}${location.search}${location.hash}`}
      replace
    />
  );
}

/** Admin pages load only after an owner enters the admin route tree. */
export default function AdminRoutes() {
  return (
    <Routes>
      <Route element={<AdminLayout />}>
        <Route index element={<AdminRedirect to="/admin/home" />} />
        <Route path="home" element={<ConfigPage section="overview" />} />

        <Route path="watching/how-it-plays" element={<WatchingHowItPlaysPage />} />
        <Route path="watching/before-the-film" element={<WatchingBeforeFilmPage />} />
        <Route path="watching/copies" element={<WatchingCopiesPage />} />
        <Route path="watching/playability" element={<WatchingPlayabilityPage />} />

        <Route
          path="library/plex"
          element={<ConfigPage section="libraries" libraryPart="plex" />}
        />
        <Route
          path="library/arrivals"
          element={<ConfigPage section="libraries" libraryPart="arrivals" />}
        />
        <Route
          path="library/fix-ups"
          element={<ConfigPage section="libraries" libraryPart="fix-ups" />}
        />
        <Route
          path="library/requests"
          element={<ConfigPage section="libraries" libraryPart="requests" />}
        />
        <Route
          path="library/knowledge"
          element={<ConfigPage section="libraries" libraryPart="knowledge" />}
        />
        <Route
          path="library/cleanup"
          element={<ConfigPage section="libraries" libraryPart="cleanup" />}
        />

        <Route path="live/channels" element={<ConfigPage section="live-channels" livePart="channels" />} />
        <Route path="live/antenna" element={<ConfigPage section="live-channels" livePart="antenna" />} />
        <Route path="live/filler" element={<ConfigPage section="live-channels" livePart="filler" />} />
        <Route path="live/weather" element={<ConfigPage section="live-channels" livePart="weather" />} />
        <Route path="live/lobby" element={<LobbyDisplayPage />} />
        <Route path="live/holidays" element={<HolidaysPage />} />
        <Route path="live/channels/studio/:channelId" element={<LiveStudioPage />} />
        <Route path="live/channels/studio/:channelId/:tab" element={<LiveStudioPage />} />

        <Route
          path="people/members"
          element={<ConfigPage section="household" householdPart="members" />}
        />
        <Route path="people/invites" element={<AccessRequestsPage />} />
        <Route
          path="people/sign-in"
          element={<ConfigPage section="household" householdPart="sign-in" />}
        />
        <Route path="people/youth" element={<YouthReviewPage />} />
        <Route path="people/curators" element={<ConfigPage section="persona" />} />
        <Route path="people/messages" element={<AdminMessagesPage />} />

        <Route path="letters/email" element={<MailSettingsPage />} />
        <Route path="letters/owner-alerts" element={<LettersOwnerAlertsPage />} />
        <Route path="letters/letters" element={<NewslettersPage />} />
        <Route path="letters/year-in-review" element={<AdminYearInReviewPage />} />

        <Route path="system/connections" element={<ConfigPage section="connections" />} />
        <Route path="system/health" element={<HealthPage />} />
        <Route path="system/tasks" element={<ScheduledTasksPage />} />
        <Route path="system/logs" element={<LogsPage />} />
        <Route path="system/network" element={<SystemNetworkPage />} />
        <Route path="system/advanced" element={<ConfigPage section="advanced" />} />

        <Route path="overview" element={<AdminRedirect to="/admin/home" />} />
        <Route path="playback" element={<LegacyPlaybackRedirect />} />
        <Route path="libraries" element={<LegacyLibrariesRedirect />} />
        <Route path="sync" element={<AdminRedirect to="/admin/library/plex" />} />
        <Route path="seerr" element={<AdminRedirect to="/admin/library/requests" />} />
        <Route path="taxonomy" element={<AdminRedirect to="/admin/library/knowledge" />} />
        <Route path="live-channels" element={<AdminRedirect to="/admin/live/channels" />} />
        <Route path="live" element={<AdminRedirect to="/admin/live/channels" />} />
        <Route path="lobby" element={<AdminRedirect to="/admin/live/lobby" />} />
        <Route path="holidays" element={<AdminRedirect to="/admin/live/holidays" />} />
        <Route path="seasonal-shelves" element={<AdminRedirect to="/admin/live/holidays" />} />
        <Route path="live-channels/shelves" element={<AdminRedirect to="/admin/live/holidays" />} />
        <Route path="household" element={<AdminRedirect to="/admin/people/members" />} />
        <Route path="members" element={<AdminRedirect to="/admin/people/members" />} />
        <Route path="access" element={<AdminRedirect to="/admin/people/invites" />} />
        <Route path="youth" element={<AdminRedirect to="/admin/people/youth" />} />
        <Route path="persona" element={<AdminRedirect to="/admin/people/curators" />} />
        <Route path="messages" element={<AdminRedirect to="/admin/people/messages" />} />
        <Route path="mail" element={<AdminRedirect to="/admin/letters/email" />} />
        <Route path="newsletters" element={<AdminRedirect to="/admin/letters/letters" />} />
        <Route path="connections" element={<AdminRedirect to="/admin/system/connections" />} />
        <Route path="health" element={<AdminRedirect to="/admin/system/health" />} />
        <Route path="dashboard" element={<AdminRedirect to="/admin/library/cleanup" />} />
        <Route path="usage" element={<AdminRedirect to="/admin/system/health?tab=usage" />} />
        <Route path="issues" element={<AdminRedirect to="/admin/library/fix-ups" />} />
        <Route path="tasks" element={<AdminRedirect to="/admin/system/tasks" />} />
        <Route path="scheduled-tasks" element={<AdminRedirect to="/admin/system/tasks" />} />
        <Route path="logs" element={<AdminRedirect to="/admin/system/logs" />} />
        <Route path="advanced" element={<AdminRedirect to="/admin/system/advanced" />} />
        <Route path="live-channels/studio/:channelId" element={<LegacyStudioRedirect />} />
        <Route path="live-channels/studio/:channelId/:tab" element={<LegacyStudioRedirect />} />
        <Route path="*" element={<AdminRedirect to="/admin/home" />} />
      </Route>
    </Routes>
  );
}
