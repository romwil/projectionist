import { Suspense, useEffect } from "react";
import WorkingLight from "./components/WorkingLight";
import { Navigate, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { useAuthGate } from "./components/UserMenu";
import { resolveDefaultHome } from "./lib/defaultHome";
import { libraryHubPath } from "./lib/libraryTabs.js";
import { isSearchShortcut } from "./lib/searchShortcut.js";
import RouteAnnouncer from "./components/RouteAnnouncer";
import PrimaryBottomNav from "./components/PrimaryBottomNav";
import SkipLink from "./components/SkipLink";
import { lazyPage } from "./lib/lazyPage";

const ChatPage = lazyPage(() => import("./pages/ChatPage"));
const AdminRoutes = lazyPage(() => import("./routes/AdminRoutes"));
const TitleDetailPage = lazyPage(() => import("./pages/TitleDetailPage"));
const LoginPage = lazyPage(() => import("./pages/LoginPage"));
const SignInCodePage = lazyPage(() => import("./pages/SignInCodePage"));
const DeviceLinkPage = lazyPage(() => import("./pages/DeviceLinkPage"));
const PrivacyPage = lazyPage(() => import("./pages/PrivacyPage"));
const AboutPage = lazyPage(() => import("./pages/AboutPage"));
const HelpPage = lazyPage(() => import("./pages/HelpPage"));
const NotFoundPage = lazyPage(() => import("./pages/NotFoundPage"));
const SettingsLayout = lazyPage(() => import("./layouts/SettingsLayout"));
const ProfilePage = lazyPage(() => import("./pages/settings/ProfilePage"));
const PlaybackSettingsPage = lazyPage(() => import("./pages/settings/PlaybackSettingsPage"));
const CuratorSettingsPage = lazyPage(() => import("./pages/settings/CuratorSettingsPage"));
const NotificationsSettingsPage = lazyPage(() => import("./pages/settings/NotificationsSettingsPage"));
const MyDataPage = lazyPage(() => import("./pages/settings/MyDataPage"));
const YouDevicesPage = lazyPage(() => import("./pages/settings/YouDevicesPage"));
const RemotePhonePage = lazyPage(() => import("./pages/RemotePhonePage"));
const SessionRemotePage = lazyPage(() => import("./pages/SessionRemotePage"));
const WatchTogetherHostPage = lazyPage(() => import("./pages/WatchTogetherHostPage"));
const LivePage = lazyPage(() => import("./pages/LivePage"));
const LiveWatchPage = lazyPage(() => import("./pages/LiveWatchPage"));
const LibraryWatchPage = lazyPage(() => import("./pages/LibraryWatchPage"));
const EpisodeDetailPage = lazyPage(() => import("./pages/EpisodeDetailPage"));
const ExplorePage = lazyPage(() => import("./pages/ExplorePage"));
const ExploreSectionPage = lazyPage(() => import("./pages/ExploreSectionPage"));
const ExploreTagPage = lazyPage(() => import("./pages/ExploreTagPage"));
const SearchPage = lazyPage(() => import("./pages/SearchPage"));
const InboxPage = lazyPage(() => import("./pages/InboxPage"));
const WhisperInboxPage = lazyPage(() => import("./pages/WhisperInboxPage"));
const PersonPage = lazyPage(() => import("./pages/PersonPage"));
const TagPage = lazyPage(() => import("./pages/TagPage"));
const TagsPage = lazyPage(() => import("./pages/TagsPage"));
const RelatedTitlesPage = lazyPage(() => import("./pages/RelatedTitlesPage"));
const ListDetailPage = lazyPage(() => import("./pages/ListDetailPage"));
const CollectionsPage = lazyPage(() => import("./pages/CollectionsPage"));
const LibraryPage = lazyPage(() => import("./pages/LibraryPage"));
const LibraryHubPage = lazyPage(() => import("./pages/LibraryHubPage"));
const JoinPage = lazyPage(() => import("./pages/JoinPage"));
const SetupWizardPage = lazyPage(() => import("./pages/SetupWizardPage"));
const YearInReviewPage = lazyPage(() => import("./pages/YearInReviewPage"));

/**
 * SPA route table — extracted from main.jsx (H1 remaining shell carve).
 */
function RedirectLegacyLibraryPage() {
  const { pageId } = useParams();
  return <Navigate to={`/library/saved/${encodeURIComponent(pageId || "")}`} replace />;
}

/** Old You addresses keep the query, so `?owner-code=1` still opens the sheet. */
function SettingsPathRedirect({ to }: { to: string }) {
  const { search, hash } = useLocation();
  return <Navigate to={`${to}${search}${hash}`} replace />;
}

function RedirectLegacyListDetail() {
  const { listId } = useParams();
  return <Navigate to={`/library/shelves/${encodeURIComponent(listId || "")}`} replace />;
}

function RedirectLegacyCollectionDetail() {
  const { listId } = useParams();
  return <Navigate to={`/library/collections/${encodeURIComponent(listId || "")}`} replace />;
}

/**
 * BD-5: "/" lands on the signed-in user's default page — Chat unless they
 * chose Explore, or Explore automatically when no LLM is configured.
 * `useAuthGate` handles the unauthenticated redirect to /login itself.
 */
function HomeRedirect() {
  const navigate = useNavigate();
  const { authReady, llmConfigured, defaultPage } = useAuthGate();

  useEffect(() => {
    if (!authReady) return;
    navigate(resolveDefaultHome({ defaultPage, llmConfigured }), { replace: true });
  }, [authReady, llmConfigured, defaultPage, navigate]);

  return null;
}

function RedirectExploreBrowse() {
  const { search } = useLocation();
  const incoming = new URLSearchParams(search);
  const extra: Record<string, string> = {};
  const mediaType = incoming.get("media_type");
  const q = incoming.get("q");
  if (mediaType) extra.media_type = mediaType;
  if (q) extra.q = q;
  return <Navigate to={libraryHubPath("browse", extra)} replace />;
}

function SearchShortcut() {
  const navigate = useNavigate();
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (!isSearchShortcut(event)) return;
      event.preventDefault();
      navigate("/search");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate]);
  return null;
}

export default function AppRoutes() {
  return (
    <>
      <SkipLink />
      <SearchShortcut />
      <WorkingLight />
      {/* A11Y-004: title every route + focus the new page's h1 + announce it. */}
      <RouteAnnouncer />
      {/* UX-014: real phone/iPad primary nav, hidden over the player and
          while an auth gate below would redirect to /login anyway. */}
      <PrimaryBottomNav />
      <Suspense fallback={<main className="app-loading">Loading…</main>}>
      <Routes>
      <Route path="/" element={<HomeRedirect />} />
      <Route path="/chat" element={<ChatPage />} />
      <Route path="/search" element={<SearchPage />} />
      <Route path="/inbox" element={<InboxPage />} />
      <Route path="/whisper" element={<WhisperInboxPage />} />
      <Route path="/year-in-review" element={<YearInReviewPage />} />
      <Route path="/year-in-review/:year" element={<YearInReviewPage />} />
      {/* BD-2: My Journey is now the badges & achievements section of the profile page. */}
      <Route path="/my-journey" element={<Navigate to="/settings/profile#badges" replace />} />
      <Route path="/explore" element={<ExplorePage />} />
      <Route path="/explore/tags" element={<TagsPage />} />
      <Route path="/explore/tag/:kind/:slug" element={<ExploreTagPage />} />
      <Route path="/explore/related" element={<RelatedTitlesPage />} />
      <Route path="/explore/plot-lab" element={<Navigate to="/explore/related" replace />} />
      <Route path="/explore/browse" element={<RedirectExploreBrowse />} />
      <Route path="/explore/engagement" element={<Navigate to="/my-journey" replace />} />
      <Route path="/explore/section/:sectionId" element={<ExploreSectionPage />} />
      <Route path="/watchlist" element={<Navigate to="/library?tab=watchlist" replace />} />
      <Route path="/live" element={<LivePage />} />
      <Route path="/live/watch" element={<LiveWatchPage />} />
      <Route path="/live/popout" element={<LiveWatchPage />} />
      <Route path="/watch/:ratingKey/popout" element={<LibraryWatchPage popout />} />
      <Route path="/watch/:ratingKey" element={<LibraryWatchPage />} />
      <Route path="/remote" element={<RemotePhonePage />} />
      <Route path="/rooms/:roomId/remote" element={<RemotePhonePage />} />
      <Route path="/remote/:sessionId" element={<SessionRemotePage />} />
      <Route path="/watch-together/:sessionId" element={<WatchTogetherHostPage />} />
      <Route path="/title/episode/:ratingKey" element={<EpisodeDetailPage />} />
      <Route path="/library" element={<LibraryHubPage />} />
      <Route path="/library/saved" element={<LibraryPage />} />
      <Route path="/library/saved/:pageId" element={<LibraryPage />} />
      <Route path="/library/shelves/:listId" element={<ListDetailPage />} />
      <Route path="/library/collections/:listId" element={<CollectionsPage />} />
      <Route path="/library/:pageId" element={<RedirectLegacyLibraryPage />} />
      <Route path="/lists" element={<Navigate to="/library?tab=shelves" replace />} />
      <Route path="/lists/:listId" element={<RedirectLegacyListDetail />} />
      <Route path="/collections" element={<Navigate to="/library?tab=collections" replace />} />
      <Route path="/collections/:listId" element={<RedirectLegacyCollectionDetail />} />
      <Route path="/tour" element={<Navigate to="/login" replace />} />
      <Route path="/setup" element={<SetupWizardPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/sign-in/code" element={<SignInCodePage />} />
      <Route path="/link" element={<DeviceLinkPage />} />
      <Route path="/join" element={<JoinPage />} />
      <Route path="/invite" element={<JoinPage />} />
      <Route path="/invite/:token" element={<JoinPage />} />
      <Route path="/privacy" element={<PrivacyPage />} />
      <Route path="/about" element={<AboutPage />} />
      <Route path="/help" element={<HelpPage />} />
      <Route path="/config" element={<Navigate to="/admin" replace />} />
      <Route path="/admin/*" element={<AdminRoutes />} />
      <Route path="/settings" element={<SettingsLayout />}>
        <Route index element={<Navigate to="profile" replace />} />
        <Route path="profile" element={<ProfilePage />} />
        <Route path="watching" element={<PlaybackSettingsPage />} />
        <Route path="playback" element={<Navigate to="/settings/watching" replace />} />
        <Route path="profile/playback" element={<Navigate to="/admin/watching/how-it-plays" replace />} />
        <Route path="voice" element={<Navigate to="/settings/curator" replace />} />
        <Route path="taste" element={<Navigate to="/settings/curator" replace />} />
        <Route path="curator" element={<CuratorSettingsPage />} />
        <Route path="letters" element={<NotificationsSettingsPage />} />
        <Route path="notifications" element={<Navigate to="/settings/letters" replace />} />
        <Route path="watchlist" element={<Navigate to="/library?tab=watchlist" replace />} />
        <Route path="lists" element={<Navigate to="/library?tab=shelves" replace />} />
        <Route path="privacy" element={<MyDataPage />} />
        <Route path="devices" element={<YouDevicesPage />} />
        <Route path="apple-tv" element={<SettingsPathRedirect to="/settings/devices" />} />
        <Route path="rooms" element={<SettingsPathRedirect to="/settings/devices" />} />
        <Route path="room-approvals" element={<Navigate to="/inbox" replace />} />
      </Route>
      <Route path="/title/:mediaType/:itemId" element={<TitleDetailPage />} />
      <Route path="/person/:personRef" element={<PersonPage />} />
      <Route path="/tag/:tagName" element={<TagPage />} />
      <Route path="*" element={<NotFoundPage />} />
      </Routes>
      </Suspense>
    </>
  );
}
