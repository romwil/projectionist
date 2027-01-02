import { beginWork } from "../lib/working.js";
import { pickQuery, type PickMood, type PickRuntime } from "../lib/memberTouches";
import { createId } from "../lib/id.js";
import { isFrontDoorRefusal, isServerDownStatus, noteServerTrouble } from "../lib/serverHealth.js";
import { formatApiError, parseApiErrorBody } from "../lib/apiError.js";
import type {
  ApiError,
  AuthMe,
  ChatMessage,
  ChatPageContext,
  ChatThread,
  ExploreHubPayload,
  Features,
  FirstRunLibrarySelection,
  FirstRunSetupState,
  FirstRunSetupStep,
  FirstRunSetupUpdatePayload,
  Job,
  JsonObject,
  JsParam,
  NotificationChannelRow,
  NotificationPrefChannel,
  NotificationPrefKind,
  NotificationPrefsMatrix,
  NotificationPrefsResponse,
  QueryParams,
  SetupLibraryRole,
  TestPushResponse,
  WeeklyLetterPreviewResponse,
  YearInReviewCards,
  YearInReviewGenreEntry,
  YearInReviewGenreShiftCard,
  YearInReviewHouseholdCard,
  YearInReviewLiveNightsCard,
  YearInReviewNextYearCard,
  YearInReviewOverviewCard,
  YearInReviewRecommendation,
  YearInReviewResponse,
  YearInReviewTitleEntry,
  YearInReviewTopTitlesCard,
} from "./types";

export type {
  ApiError,
  AuthMe,
  AuthUser,
  ChatBlock,
  ChatContext,
  ChatMessage,
  ChatPageContext,
  ChatPageContextType,
  ChatThread,
  FirstRunLibrarySelection,
  FirstRunSetupState,
  FirstRunSetupStep,
  FirstRunSetupUpdatePayload,
  Persona,
  SetupLibraryRole,
  ExploreHubPayload,
  NotificationChannelRow,
  NotificationPrefChannel,
  NotificationPrefKind,
  NotificationPrefsMatrix,
  NotificationPrefsResponse,
  TestPushResponse,
  WeeklyLetterPreviewResponse,
  YearInReviewCards,
  YearInReviewGenreEntry,
  YearInReviewGenreShiftCard,
  YearInReviewHouseholdCard,
  YearInReviewLiveNightsCard,
  YearInReviewNextYearCard,
  YearInReviewOverviewCard,
  YearInReviewRecommendation,
  YearInReviewResponse,
  YearInReviewTitleEntry,
  YearInReviewTopTitlesCard,
  FeatureFlags,
  Features,
  HubRail,
  HubWarming,
  Job,
  JobProgress,
  JsonObject,
  JsParam,
  LibraryItem,
  QueryParams,
  RecommendationExplanation,
  RecommendationReason,
  RecommendationWhy,
} from "./types";

export { formatApiError, parseApiErrorBody };

const API = "/api";
const SESSION_KEY = "curatorx_session";
const ACTIVE_LENS_KEY = "curatorx_active_lens";
const CHAT_TIMEOUT_MS = 120_000;

function throwApiError(text: string, statusText: string, status: number): never {
  const error = new Error(parseApiErrorBody(text, statusText, status)) as ApiError;
  error.status = status;
  try {
    error.body = JSON.parse(text);
  } catch {
    error.body = null;
  }
  throw error;
}

export async function api<T = JsonObject>(path: string, options: RequestInit = {}): Promise<T> {
  const endWork = beginWork();
  try {
    return await request<T>(path, options);
  } finally {
    endWork();
  }
}

async function request<T>(path: string, options: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API}${path}`, {
      credentials: "include",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
  } catch (error) {
    // A network error (not an abort) may mean the server is gone: "Back in a moment" checks.
    if (!(error instanceof DOMException && error.name === "AbortError")) noteServerTrouble();
    throw error;
  }
  if (!response.ok) {
    if (isServerDownStatus(response.status) || isFrontDoorRefusal(response)) noteServerTrouble();
    const text = await response.text();
    throwApiError(text, response.statusText, response.status);
  }
  if (response.status === 204) return null as T;
  const data: unknown = await response.json();
  return data as T;
}

export function sessionId() {
  let value = localStorage.getItem(SESSION_KEY);
  if (!value) {
    value = createId({ compact: true });
    localStorage.setItem(SESSION_KEY, value);
  }
  return value;
}

export function setActiveSession(nextSessionId: string | null | undefined) {
  if (nextSessionId) {
    localStorage.setItem(SESSION_KEY, nextSessionId);
  } else {
    localStorage.removeItem(SESSION_KEY);
  }
}

function normalizeChatThread(raw: JsonObject): ChatThread {
  const sid = String(raw.session_id || raw.id || "");
  const title =
    String(raw.title || raw.thread_title || "New conversation").trim() || "New conversation";
  return {
    ...raw,
    id: sid,
    session_id: sid,
    title,
    thread_title: String(raw.thread_title || title),
  };
}

export async function listThreads(): Promise<ChatThread[]> {
  const res = await api<ChatThread[] | { threads?: ChatThread[] }>("/chat/threads");
  const list = Array.isArray(res) ? res : Array.isArray(res?.threads) ? res.threads : [];
  return list.map((item) => normalizeChatThread(item));
}

export async function createThread(payload: JsonObject = {}): Promise<ChatThread> {
  const res = await api<ChatThread>("/chat/threads", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  return normalizeChatThread(res || {});
}

export async function getThreadMessages(sessionId: string) {
  return api<{ session_id?: string; messages?: ChatMessage[]; thread?: ChatThread }>(
    `/chat/threads/${encodeURIComponent(sessionId)}/messages`,
  );
}

export async function saveLibraryPage(payload: JsonObject) {
  return api("/saved-library", { method: "POST", body: JSON.stringify(payload) });
}

export async function listLibraryPages(query: string = "") {
  return api<JsParam>(`/saved-library?q=${encodeURIComponent(query)}`);
}

export async function getLibraryPage(pageId: string) {
  return api(`/saved-library/${encodeURIComponent(pageId)}`);
}

export async function deleteLibraryPage(pageId: string) {
  return api(`/saved-library/${encodeURIComponent(pageId)}`, { method: "DELETE" });
}

/** Notify household peers about an account-scoped saved page (never a public link). */
export async function shareLibraryPage(pageId: string, payload: JsonObject) {
  return api(`/saved-library/${encodeURIComponent(pageId)}/share`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getFeatures() {
  return api<Features>("/features");
}

export async function issueDeviceSetup() {
  return api("/devices/setup", { method: "POST" });
}

export async function getNetworkExposure() {
  return api("/network/exposure");
}

export async function getSetupHandshake() {
  return api("/setup/handshake");
}

export async function commitSetup(payload: JsonObject) {
  return api("/setup/commit", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: read the first-run setup state machine (11h, design/specs/auth.md §4). */
export async function getFirstRunSetup(): Promise<FirstRunSetupState> {
  return api<FirstRunSetupState>("/setup");
}

/** Owner: save first-run setup choices, mark setup complete, or dismiss the reminder. */
export async function saveFirstRunSetup(
  payload: FirstRunSetupUpdatePayload,
): Promise<FirstRunSetupState> {
  return api<FirstRunSetupState>("/setup", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: save or skip a single first-run setup step (plex | libraries | invite | done). */
export async function saveFirstRunSetupStep(
  step: FirstRunSetupStep,
  payload: FirstRunSetupUpdatePayload = {},
): Promise<FirstRunSetupState> {
  return api<FirstRunSetupState>(`/setup/${encodeURIComponent(step)}`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function testPlex(settings: JsonObject = {}) {
  return testService("plex", settings);
}

export async function getPlexMachineId() {
  const payload = await api("/plex/machine-id");
  return String(payload?.machine_id || "").trim();
}

export async function getHealth() {
  return api("/health");
}

export async function getAuthMe() {
  const response = await fetch(`${API}/auth/me`, {
    credentials: "include",
    headers: { "Content-Type": "application/json" },
  });
  if (isFrontDoorRefusal(response)) noteServerTrouble();
  if (response.status === 401) {
    return null;
  }
  if (!response.ok) {
    const text = await response.text();
    throw new Error(parseApiErrorBody(text, response.statusText, response.status));
  }
  const data: JsonObject = await response.json();
  return data as AuthMe;
}

export async function patchAuthMe(payload: JsonObject) {
  return api("/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

/** Upload a profile picture (multipart). Returns `{ user, authenticated }`. */
export async function uploadAuthAvatar(file: File) {
  const body = new FormData();
  body.append("file", file);
  const response = await fetch(`${API}/auth/me/avatar`, {
    method: "POST",
    credentials: "include",
    body,
  });
  if (!response.ok) {
    const text = await response.text();
    throwApiError(text, response.statusText, response.status);
  }
  const data: JsonObject = await response.json();
  return data as AuthMe;
}

export { resolveAvatarSrc } from "../lib/avatarSrc.js";

export async function listHouseholdPeers() {
  return api("/household/peers");
}

export async function listRecommendations(params: QueryParams = {}) {
  const query = new URLSearchParams();
  if (params.unread_only) query.set("unread_only", "true");
  if (params.limit) query.set("limit", String(params.limit));
  const suffix = query.toString() ? `?${query}` : "";
  return api(`/recommendations${suffix}`);
}

export async function createRecommendations(payload: JsonObject) {
  return api("/recommendations", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function markRecommendationsSeen(payload: JsonObject) {
  return api("/recommendations/seen", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listNotifications(params: QueryParams = {}) {
  const query = new URLSearchParams();
  if (params.unread_only) query.set("unread_only", "true");
  if (params.status) query.set("status", String(params.status));
  if (params.sort) query.set("sort", String(params.sort));
  if (params.limit) query.set("limit", String(params.limit));
  if (params.offset) query.set("offset", String(params.offset));
  if (params.kind) query.set("kind", String(params.kind));
  const suffix = query.toString() ? `?${query}` : "";
  return api(`/notifications${suffix}`);
}

export async function markNotificationsRead(payload: JsonObject) {
  return api("/notifications/read", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Household messages live for this member (design/specs/system.md §3). */
export async function listHouseholdMessages() {
  return api<{ items: HouseholdMessage[] }>("/household-messages");
}

/** Close the banner for this member; the bell keeps the note. */
export async function dismissHouseholdMessage(messageId: string) {
  return api(`/household-messages/${encodeURIComponent(messageId)}/dismiss`, { method: "POST" });
}

/** Owner: messages sent before, newest first. */
export async function listSentHouseholdMessages() {
  return api<{ items: SentHouseholdMessage[] }>("/admin/household-messages");
}

/** Owner: send a note to everyone, the adults, or chosen members. */
export async function sendHouseholdMessage(payload: {
  body: string;
  audience: "everyone" | "adults" | "members";
  member_ids?: string[];
  banner?: boolean;
  email?: boolean;
  push?: boolean;
  days?: number;
}) {
  return api<{ message: SentHouseholdMessage }>("/admin/household-messages", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: take a message back from every inbox, bell and banner. */
export async function withdrawHouseholdMessage(messageId: string) {
  return api<{ message: SentHouseholdMessage }>(
    `/admin/household-messages/${encodeURIComponent(messageId)}/withdraw`,
    { method: "POST" },
  );
}

export type SentHouseholdMessage = {
  id: string;
  body: string;
  from_user_id: string | null;
  audience: "everyone" | "adults" | "members";
  member_ids: string[];
  banner: boolean;
  email: boolean;
  push: boolean;
  created_at: number;
  expires_at: number;
  withdrawn_at: number | null;
  recipients?: number;
  read_count?: number;
  status?: "live" | "expired" | "withdrawn";
};

export type HouseholdMessage = {
  id: string;
  notification_id: string;
  body: string;
  from_name: string;
  created_at: number;
  expires_at: number;
  read: boolean;
  banner: boolean;
};

export async function bindNotificationThread(notificationId: string, sessionId: string) {
  return api(`/notifications/${encodeURIComponent(notificationId)}/thread`, {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId }),
  });
}

export async function markNotificationsSeen(payload: JsonObject) {
  return api("/notifications/seen", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listWhispers(params: QueryParams = {}) {
  const query = new URLSearchParams();
  if (params.unread_only) query.set("unread_only", "true");
  if (params.limit) query.set("limit", String(params.limit));
  const suffix = query.toString() ? `?${query}` : "";
  return api(`/whispers${suffix}`);
}

export async function markWhispersSeen(payload: JsonObject) {
  return api("/whispers/seen", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function testMailSend(payload: JsonObject = {}) {
  return api("/admin/mail/test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: each email layout rendered with sample data. */
export async function getMailPreviews() {
  return api("/admin/mail/previews");
}

/** Owner: send one sample layout to yourself. */
export async function sendMailPreviewTest(payload: JsonObject) {
  return api("/admin/mail/previews/send-test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Member: this week's letter as it would arrive. */
export async function getMyLetterPreview() {
  return api("/me/email/letter-preview");
}

/** Member: weekly letter preview via the settings contract route. */
export async function getWeeklyLetterPreview(): Promise<WeeklyLetterPreviewResponse> {
  return api<WeeklyLetterPreviewResponse>("/me/weekly-letter/preview");
}

/** Member: per-kind × channel notification preferences matrix. */
export async function getNotificationPrefs(): Promise<NotificationPrefsResponse> {
  return api<NotificationPrefsResponse>("/me/notification-prefs");
}

/** Member: update one or more entries in the notification preferences matrix. */
export async function putNotificationPrefs(
  prefs: Partial<Record<NotificationPrefKind, Partial<NotificationChannelRow>>>,
): Promise<NotificationPrefsResponse> {
  return api<NotificationPrefsResponse>("/me/notification-prefs", {
    method: "PUT",
    body: JSON.stringify({ prefs }),
  });
}

/** Member: send a test push notification through configured Apprise destinations. */
export async function sendTestPush(): Promise<TestPushResponse> {
  return api<TestPushResponse>("/me/test-push", { method: "POST" });
}

export async function getPushKey(): Promise<{ public_key: string }> {
  return api<{ public_key: string }>("/me/push-key");
}

export async function postPushSubscription(payload: {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}): Promise<{ ok: boolean; id: string }> {
  return api("/me/push-subscriptions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function deletePushSubscription(
  endpoint: string,
): Promise<{ ok: boolean; removed: boolean }> {
  return api("/me/push-subscriptions", {
    method: "DELETE",
    body: JSON.stringify({ endpoint }),
  });
}

/** Member: send this week's letter to yourself. */
export async function sendMyLetterTest() {
  return api("/me/email/letter-test", { method: "POST" });
}

export async function testAppriseSend(payload: JsonObject = {}) {
  return api("/admin/apprise/test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Member self-serve: test a single Apprise destination URL. */
export async function testMyAppriseSend(payload: JsonObject = {}) {
  return api("/auth/me/apprise/test", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner-only: fan out the weekly newsletter now (self / selected / all opt-ins). */
export async function generateWeeklyNewsletter(payload: JsonObject = {}) {
  return api("/admin/weekly-newsletter/generate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getWeeklyNewsletterStatus() {
  return api("/admin/weekly-newsletter/status");
}

export async function cancelWeeklyNewsletter() {
  return api("/admin/weekly-newsletter/cancel", { method: "POST" });
}

/** Member: fetch own Year in Review reel + 6-card showcase for a calendar year. */
export async function getYearInReview(year: number): Promise<YearInReviewResponse> {
  return api(`/year-in-review/${encodeURIComponent(year)}`);
}

/** Owner-only: generate (and optionally notify) own Year in Review. */
export async function generateYearInReview(payload: JsonObject = {}) {
  return api("/admin/year-in-review/generate", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getYearInReviewStatus() {
  return api("/admin/year-in-review/status");
}

export async function cancelYearInReview() {
  return api("/admin/year-in-review/cancel", { method: "POST" });
}

/** Owner: list Plex movies missing from Radarr. */
export async function listRadarrOwnedNotIndexed(limit: number = 50) {
  return api(`/admin/radarr/owned-not-indexed?limit=${encodeURIComponent(limit)}`);
}

/** Owner: register on-disk movies into Radarr without download search. */
export async function registerRadarrExisting(payload: JsonObject = {}) {
  return api("/admin/radarr/register-existing", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: poll Register in Radarr progress. */
export async function getRadarrRegisterStatus() {
  return api("/admin/radarr/register-existing/status");
}

/** Owner: cancel remaining Register in Radarr titles. */
export async function cancelRadarrRegister() {
  return api("/admin/radarr/register-existing/cancel", { method: "POST" });
}

/** Owner: start a Sonarr aired-missing scan (background job). */
export async function startSonarrMissingScan(payload: JsonObject = {}) {
  return api("/admin/sonarr/missing/scan", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: poll Sonarr missing-scan progress and last result. */
export async function getSonarrMissingStatus() {
  return api("/admin/sonarr/missing/status");
}

/** Owner: queue EpisodeSearch batches for scanned (or supplied) episode ids. */
export async function searchSonarrMissing(payload: JsonObject = {}) {
  return api("/admin/sonarr/missing/search", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner: cancel remaining queued EpisodeSearch commands in Sonarr. */
export async function cancelSonarrMissing() {
  return api("/admin/sonarr/missing/cancel", { method: "POST" });
}

export interface JoinPreferences {
  preferredName?: string;
  curatorId?: string;
  uiTheme?: "lights_up" | "lights_down" | "system";
}

export interface PublicCurator {
  id: string;
  name: string;
  preset_name: string;
  tagline: string;
  personality: string;
  voice: string;
  sample_note: string;
  youth_friendly: boolean;
  avatar: string;
  avatar_key: string;
  accent_tone: string;
}

export interface CuratorsRosterResponse {
  curators: PublicCurator[];
  default_curator_id: string;
  default_youth_curator_id: string;
}

export interface JoinInviteInfo {
  inviter_display_name: string;
  role: string;
  expires_at: number;
  is_youth: boolean;
  allowed_methods: string[];
  curator_id?: string | null;
  curator?: PublicCurator | null;
  curator_locked?: boolean;
  youth_max_rating?: string | null;
  plex_matched?: boolean;
}

export interface ValidateInviteResponse {
  valid: boolean;
  invite: JoinInviteInfo;
}

export async function getCurators({
  youthOnly,
}: { youthOnly?: boolean } = {}): Promise<CuratorsRosterResponse> {
  const search = new URLSearchParams();
  if (youthOnly) search.set("youth_only", "true");
  return api(`/curators${search.toString() ? `?${search}` : ""}`);
}

export async function startPlexPinLogin({
  inviteToken,
  preferredName,
  curatorId,
  uiTheme,
}: { inviteToken?: string } & JoinPreferences = {}) {
  const search = new URLSearchParams();
  if (inviteToken) search.set("invite_token", inviteToken);
  const body: JsonObject = {};
  if (inviteToken) body.invite_token = inviteToken;
  if (preferredName?.trim()) body.preferred_name = preferredName.trim();
  if (curatorId?.trim()) body.curator_id = curatorId.trim();
  if (uiTheme) body.ui_theme = uiTheme;
  const hasBody = Object.keys(body).length > 0;
  return api(`/auth/plex/pin${search.toString() ? `?${search}` : ""}`, {
    method: "POST",
    ...(hasBody ? { body: JSON.stringify(body) } : {}),
  });
}

export interface DeviceCodeIssueResponse {
  poll_token: string;
  code: string;
  qr_url: string;
  expires_in_seconds: number;
  expires_at: number;
  status: "pending";
}

export type DeviceCodePollResponse =
  | { status: "pending"; expires_at: number; expires_in_seconds: number }
  | { status: "approved"; authenticated: true; user: Record<string, unknown> }
  | { status: "expired"; detail?: string };

export interface DeviceCodeApproveResponse {
  status: "approved";
  label: string;
}

/** Issue a short-lived 6-character code and poll token for browser code sign-in (11h). */
export async function issueDeviceCode(label?: string): Promise<DeviceCodeIssueResponse> {
  return api("/auth/device-code", {
    method: "POST",
    body: JSON.stringify(label ? { label } : {}),
  });
}

/** Poll a pending browser sign-in code. HTTP 410 is returned as { status: "expired" }. */
export async function pollDeviceCode(pollToken: string): Promise<DeviceCodePollResponse> {
  const res = await fetch(`${API}/auth/device-code/${encodeURIComponent(pollToken)}`, {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  let payload: any = null;
  try {
    payload = await res.json();
  } catch {
    payload = null;
  }
  if (res.status === 410) {
    return {
      status: "expired",
      detail: typeof payload?.detail === "string" ? payload.detail : undefined,
    };
  }
  if (!res.ok) {
    if (isServerDownStatus(res.status)) noteServerTrouble();
    throwApiError(JSON.stringify(payload || {}), res.statusText, res.status);
  }
  return payload as DeviceCodePollResponse;
}

/** Signed-in member approves a waiting browser sign-in code from /link. */
export async function approveDeviceCode(
  code: string,
  ownerCode?: string,
): Promise<DeviceCodeApproveResponse> {
  return api("/auth/device-code/approve", {
    method: "POST",
    body: JSON.stringify({ code, owner_code: ownerCode }),
  });
}

export async function pollPlexPinLogin(pinId: string, { peek }: { peek?: boolean } = {}) {
  const search = peek ? "?peek=1" : "";
  return api(`/auth/plex/pin/${encodeURIComponent(pinId)}${search}`);
}

export async function linkPlexAccount({ pinId, password }: { pinId?: string; password?: string }) {
  return api("/auth/plex/link", {
    method: "POST",
    body: JSON.stringify({ pin_id: pinId, password }),
  });
}

export async function registerLocalUser(username: string, password: string) {
  return api("/auth/local/register", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export async function loginWithLocal(
  username: string,
  password: string,
  { code }: { code?: string } = {},
) {
  return api("/auth/local/login", {
    method: "POST",
    body: JSON.stringify({
      username,
      password,
      ...(code ? { code } : {}),
    }),
  });
}

export async function beginPasskeyLogin() {
  return api("/auth/passkey/login/begin", { method: "POST", body: JSON.stringify({}) });
}

export async function finishPasskeyLogin(challengeId: string, credential: Record<string, unknown>) {
  return api("/auth/passkey/login/finish", {
    method: "POST",
    body: JSON.stringify({ challenge_id: challengeId, credential }),
  });
}

export async function finishNativeSheet(payload: {
  kind: string;
  label: string;
  code_challenge: string;
  state?: string;
}) {
  return api("/auth/native/sheet/finish", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function beginPasskeyRegister() {
  return api("/me/passkeys/begin", { method: "POST", body: JSON.stringify({}) });
}

export async function finishPasskeyRegister(
  challengeId: string,
  credential: Record<string, unknown>,
  name: string,
) {
  return api("/me/passkeys/finish", {
    method: "POST",
    body: JSON.stringify({ challenge_id: challengeId, credential, name }),
  });
}

export async function listMyPasskeys() {
  return api("/me/passkeys");
}

export async function deleteMyPasskey(passkeyId: string) {
  return api(`/me/passkeys/${encodeURIComponent(passkeyId)}`, { method: "DELETE" });
}

export async function getSignInMethods() {
  return api("/admin/sign-in/methods");
}

export async function checkRecoveryCode(code: string) {
  return api("/admin/sign-in/recovery/check", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function startOidcLogin({
  inviteToken,
  preferredName,
  curatorId,
  uiTheme,
}: { inviteToken?: string } & JoinPreferences = {}) {
  const search = new URLSearchParams();
  if (inviteToken) search.set("invite_token", inviteToken);
  if (preferredName?.trim()) search.set("preferred_name", preferredName.trim());
  if (curatorId?.trim()) search.set("curator_id", curatorId.trim());
  if (uiTheme) search.set("ui_theme", uiTheme);
  return api(`/auth/oidc/authorize${search.toString() ? `?${search}` : ""}`);
}

export async function logout() {
  return api("/auth/logout", { method: "POST" });
}

export async function changePassword(currentPassword: string, newPassword: string) {
  return api("/auth/password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

export async function setPassword(newPassword: string) {
  return api("/auth/password/set", {
    method: "POST",
    body: JSON.stringify({ new_password: newPassword }),
  });
}

export async function signOutEverywhere() {
  return api("/auth/sign-out-everywhere", { method: "POST" });
}

export async function getMyProfile() {
  return api("/me/profile");
}

export async function listMySignIns() {
  return api("/me/sign-ins");
}

export async function signOutMyBrowser(signInId: string) {
  return api(`/me/sign-ins/${encodeURIComponent(signInId)}/sign-out`, { method: "POST" });
}

export async function resetUserPassword(userId: string, newPassword: string) {
  return api(`/users/${encodeURIComponent(userId)}/reset-password`, {
    method: "POST",
    body: JSON.stringify({ new_password: newPassword }),
  });
}

export async function listUsers() {
  return api("/users");
}

export async function updateUserRole(userId: string, role: string) {
  return api(`/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify({ role }),
  });
}

export async function patchUserDisabled(userId: string, disabled: boolean) {
  return api(`/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify({ disabled: Boolean(disabled) }),
  });
}

/** Turning Youth on for an existing account is refused unless `confirmed` is true. */
export async function patchUserYouthMode(userId: string, isYouth: boolean, confirmed = false) {
  return api(`/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify({ is_youth: Boolean(isYouth), confirm_youth: Boolean(confirmed) }),
  });
}

/** Owner-only: let an adult member's Radarr/Sonarr adds skip the owner's confirm. */
export async function patchUserAutoconfirmAdds(userId: string, enabled: boolean) {
  return api(`/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify({ autoconfirm_adds: Boolean(enabled) }),
  });
}

/** Settings → My data: the signed-in account's memory notes only. */
export async function listMyMemoryNotes() {
  return api<{ notes: Array<{ id: string; kind?: string; text?: string; updated_at?: number }> }>(
    "/me/memory/notes",
  );
}

export async function deleteMyMemoryNote(noteId: string) {
  return api(`/me/memory/notes/${encodeURIComponent(noteId)}`, { method: "DELETE" });
}

/** Settings → My data: what the owner did to this account (PRIV-023). */
export async function listMyOwnerAccess() {
  return api<{
    items: Array<{
      created_at: number;
      event: string;
      label: string;
      outcome?: string;
      actor_name?: string;
    }>;
  }>("/me/owner-access");
}

/** Delete my data: everything except the account row. Needs the typed phrase. */
export async function eraseMyData(confirm: string) {
  return api<{ total: number; erased: Record<string, number> }>("/me/data/erase", {
    method: "POST",
    body: JSON.stringify({ confirm }),
  });
}

export async function deleteUser(userId: string) {
  return api(`/users/${encodeURIComponent(userId)}`, {
    method: "DELETE",
  });
}

export async function syncUserSeerr(userId: string, authToken: string) {
  return api(`/users/${encodeURIComponent(userId)}/sync-seerr`, {
    method: "POST",
    body: JSON.stringify({ auth_token: authToken }),
  });
}

export async function listSeerrRequests(params: QueryParams = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return api(`/requests${query ? `?${query}` : ""}`);
}

export async function getThreadFeedback(sessionId: string) {
  return api<{ items?: JsonObject[] }>(`/chat/threads/${encodeURIComponent(sessionId)}/feedback`);
}

export async function submitMessageFeedback(
  messageId: string,
  sessionId: string,
  feedback: string | null,
) {
  if (!feedback) {
    const query = new URLSearchParams({ session_id: sessionId });
    return api(`/chat/messages/${encodeURIComponent(messageId)}/feedback?${query.toString()}`, {
      method: "DELETE",
    });
  }
  return api(`/chat/messages/${encodeURIComponent(messageId)}/feedback`, {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId, feedback }),
  });
}

export async function listReviews(params: QueryParams = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return api(`/reviews${query ? `?${query}` : ""}`);
}

export async function savePreference(payload: JsonObject) {
  return api("/preferences", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export async function saveReview(payload: JsonObject) {
  const response = await fetch(`${API}/reviews`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (response.status === 409 && data?.detail?.code === "plex_rating_conflict") {
    const conflict = new Error(data.detail.message || "Plex rating conflict") as ApiError;
    conflict.code = "plex_rating_conflict";
    conflict.conflict = data.detail;
    throw conflict;
  }
  if (!response.ok) {
    throw new Error(parseApiErrorBody(text, response.statusText, response.status));
  }
  return data;
}

export async function listReviewPrompts(limit: number = 5) {
  return api(`/reviews/prompts?limit=${encodeURIComponent(limit)}`);
}

export async function dismissReviewPrompt(promptId: string | number) {
  return api(`/reviews/prompts/${encodeURIComponent(promptId)}/dismiss`, {
    method: "POST",
  });
}

export async function updateThreadTitle(
  sessionId: string,
  threadTitle: string | JsonObject,
): Promise<ChatThread> {
  const body =
    typeof threadTitle === "string"
      ? { title: threadTitle, thread_title: threadTitle }
      : { thread_title: threadTitle };
  const res = await api<ChatThread>(`/chat/threads/${encodeURIComponent(sessionId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
  return normalizeChatThread(res || {});
}

export async function deleteThread(sessionId: string): Promise<{ deleted?: boolean }> {
  return api<{ deleted?: boolean }>(`/chat/threads/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

export function getStoredActiveLensId() {
  return localStorage.getItem(ACTIVE_LENS_KEY);
}

export function setStoredActiveLensId(lensId: string) {
  if (lensId) {
    localStorage.setItem(ACTIVE_LENS_KEY, lensId);
  } else {
    localStorage.removeItem(ACTIVE_LENS_KEY);
  }
}

export async function listLenses() {
  return api("/lenses");
}

export async function getActiveLens() {
  return api("/lenses/active");
}

export async function setActiveLens(lensId: string) {
  const lens = await api("/lenses/active", {
    method: "PUT",
    body: JSON.stringify({ lens_id: lensId }),
  });
  setStoredActiveLensId(lens.lens_id);
  return lens;
}

export async function createLens(payload: JsonObject) {
  return api("/lenses", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateLens(lensId: string, payload: JsonObject) {
  return api(`/lenses/${encodeURIComponent(lensId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function getPersona() {
  return api("/persona");
}

export async function getPersonaPresets() {
  return api<JsParam>("/persona/presets");
}

export async function getPersonaPreview(params: QueryParams = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null) {
      query.set(key, String(value));
    }
  }
  const suffix = query.toString() ? `?${query.toString()}` : "";
  return api(`/persona/preview${suffix}`);
}

export async function putPersona(payload: JsonObject) {
  return api("/persona", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function getSystemConfig() {
  return api("/system-config");
}

export async function getAdminLogs({ limit = 300, level, logger, q }: JsonObject = {}) {
  const params = new URLSearchParams();
  if (limit != null) params.set("limit", String(limit));
  if (level) params.set("level", level);
  if (logger) params.set("logger", logger);
  if (q) params.set("q", q);
  const qs = params.toString();
  return api(`/admin/logs${qs ? `?${qs}` : ""}`);
}

export async function putSystemConfig(values: JsonObject) {
  return api("/system-config", {
    method: "PUT",
    body: JSON.stringify({ values }),
  });
}

export async function listWatchlist({ enrich = false }: JsonObject = {}) {
  return api(`/watchlist${enrich ? "?enrich=1" : ""}`);
}

export async function addWatchlistPin(payload: JsonObject) {
  return api("/watchlist", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function removeWatchlistPin(pinId?: string | number | null) {
  return api(`/watchlist/${encodeURIComponent(String(pinId ?? ""))}`, {
    method: "DELETE",
  });
}

export async function getWatchlistSync() {
  return api("/watchlist/sync");
}

export async function updateWatchlistSync(payload: JsonObject) {
  return api("/watchlist/sync", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function runWatchlistSync(payload: JsonObject = { direction: "both" }) {
  return api("/watchlist/sync", {
    method: "POST",
    body: JSON.stringify(payload || { direction: "both" }),
  });
}

export type CuratedListSource = "mine" | "shared" | "curator";

export interface CuratedListOwner {
  id: string;
  name: string;
}

export interface CuratedListShare {
  member_id: string;
  name: string;
  can_edit: boolean;
  created_at?: number;
}

export interface CuratedListItem {
  id: string;
  list_id: string;
  media_type: "movie" | "show" | string;
  tmdb_id?: number | null;
  title: string;
  position: number;
  note: string;
  created_at?: number;
  added_by_user_id?: string | null;
  added_by_name?: string;
  year?: number | null;
  runtime_min?: number | null;
  duration_ms?: number | null;
  poster_url?: string;
  rating_key?: string | null;
  in_library?: boolean;
  content_rating?: string;
  /** Course module this title belongs to (consecutive items share one). */
  group_title?: string;
  group_subtitle?: string;
  /** The requesting member's own progress (enriched lists only). */
  watch_state?: "watched" | "in_progress" | "unwatched" | string;
  view_offset_ms?: number;
}

export interface CourseNextItem {
  id: string;
  title: string;
  year?: number | null;
  rating_key?: string | null;
  in_library?: boolean;
  poster_url?: string;
  group_title?: string;
  watch_state?: string;
  view_offset_ms?: number;
}

export interface CuratedList {
  id: string;
  user_id: string;
  name: string;
  description: string;
  list_kind: "playlist" | "course" | string;
  visibility: "private" | "household" | string;
  owner?: CuratedListOwner | null;
  shared_with?: CuratedListShare[];
  source?: CuratedListSource | string;
  curator_name?: string;
  copied_from_list_id?: string | null;
  can_edit?: boolean;
  is_owner?: boolean;
  total_runtime_ms?: number;
  total_runtime_min?: number;
  preview_posters?: string[];
  created_at?: number;
  updated_at?: number;
  item_count?: number;
  items?: CuratedListItem[];
  /** The requesting member's progress through the list. */
  watched_count?: number;
  studied_count?: number;
  in_progress_count?: number;
  next_item_id?: string | null;
  /** Courses: the next title to watch, on list index rows too. */
  next_item?: CourseNextItem | null;
}

export async function listCuratedLists(params: { source?: string } = {}) {
  const query = new URLSearchParams();
  if (params.source && params.source !== "all") {
    query.set("source", params.source);
  }
  const suffix = query.toString() ? `?${query}` : "";
  return api(`/lists${suffix}`);
}

export async function createCuratedList(payload: JsonObject) {
  return api("/lists", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getCuratedList(listId: string) {
  return api(`/lists/${encodeURIComponent(listId)}`);
}

export async function updateCuratedList(listId: string, payload: JsonObject) {
  return api(`/lists/${encodeURIComponent(listId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteCuratedList(listId: string) {
  return api(`/lists/${encodeURIComponent(listId)}`, {
    method: "DELETE",
  });
}

export async function addCuratedListItem(listId: string, payload: JsonObject) {
  return api(`/lists/${encodeURIComponent(listId)}/items`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function deleteCuratedListItem(listId: string, itemId: string | number) {
  return api(`/lists/${encodeURIComponent(listId)}/items/${encodeURIComponent(itemId)}`, {
    method: "DELETE",
  });
}

/** Owner authoring: set a course step's note and/or ordering position. */
export async function updateCuratedListItem(
  listId?: string | number | null,
  itemId?: string | number | null,
  payload: JsonObject = {},
) {
  return api(
    `/lists/${encodeURIComponent(String(listId ?? ""))}/items/${encodeURIComponent(String(itemId ?? ""))}`,
    {
      method: "PATCH",
      body: JSON.stringify(payload),
    },
  );
}

/** Persist a new item order for a curated list (owners, editors, or copy-on-edit for curator lists). */
export async function reorderCuratedListItems(listId: string, itemIds: string[]) {
  return api(`/lists/${encodeURIComponent(listId)}/items/order`, {
    method: "PATCH",
    body: JSON.stringify({ item_ids: itemIds }),
  });
}

/** Owner-only: share a list with a household member or update their edit permission. */
export async function shareCuratedList(
  listId: string,
  payload: { member_id: string; can_edit: boolean },
) {
  return api(`/lists/${encodeURIComponent(listId)}/share`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner-only: revoke a household member's share on a list. */
export async function unshareCuratedList(listId: string, memberId: string) {
  return api(`/lists/${encodeURIComponent(listId)}/share/${encodeURIComponent(memberId)}`, {
    method: "DELETE",
  });
}

/** Owner-only: publish a list to household members or make it private again. */
export async function setCuratedListVisibility(listId: string, visibility: string) {
  return api(`/lists/${encodeURIComponent(listId)}`, {
    method: "PATCH",
    body: JSON.stringify({ visibility }),
  });
}

/** Household-visible published collections/courses (any signed-in member). */
export async function listPublishedCollections() {
  return api<JsParam>("/collections");
}

export async function getPublishedCollection(listId: string) {
  return api<JsParam>(`/collections/${encodeURIComponent(listId)}`);
}

export async function createAccessRequest(payload: JsonObject) {
  return api("/access-requests", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listAccessRequests({ status }: JsonObject = {}) {
  const search = new URLSearchParams();
  if (status) search.set("status", status);
  return api(`/admin/access-requests${search.toString() ? `?${search}` : ""}`);
}

export async function approveAccessRequest(requestId: string | number, payload: JsonObject = {}) {
  return api(`/admin/access-requests/${encodeURIComponent(requestId)}/approve`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function denyAccessRequest(requestId: string | number) {
  return api(`/admin/access-requests/${encodeURIComponent(requestId)}/deny`, {
    method: "POST",
  });
}

export async function listInvites({ status }: JsonObject = {}) {
  const search = new URLSearchParams();
  if (status) search.set("status", status);
  return api(`/admin/invites${search.toString() ? `?${search}` : ""}`);
}

export async function listLinkedAccounts() {
  return api("/linked-accounts");
}

export async function unlinkLinkedAccount(provider: string) {
  return api(`/linked-accounts/${encodeURIComponent(provider)}/unlink`, {
    method: "POST",
  });
}

export async function listPlexUsersForInvite() {
  return api("/admin/plex-users");
}

export async function createInvite(payload: JsonObject = {}) {
  return api("/admin/invites", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function revokeInvite(inviteId: string | number) {
  return api(`/admin/invites/${encodeURIComponent(inviteId)}/revoke`, {
    method: "POST",
  });
}

export async function validateInvite(token: string): Promise<ValidateInviteResponse> {
  const search = new URLSearchParams({ token });
  return api(`/invites/validate?${search}`);
}

export async function redeemInviteLocal({
  token,
  username,
  password,
  preferredName,
  curatorId,
  uiTheme,
}: {
  token: string;
  username: string;
  password: string;
} & JoinPreferences) {
  const body: JsonObject = { token, username, password };
  if (preferredName?.trim()) body.preferred_name = preferredName.trim();
  if (curatorId?.trim()) body.curator_id = curatorId.trim();
  if (uiTheme) body.ui_theme = uiTheme;
  return api("/invites/redeem/local", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function createMediaIssue(payload: JsonObject) {
  return api("/media-issues", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listMediaIssues(params: QueryParams = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  return api(`/media-issues${search.toString() ? `?${search}` : ""}`);
}

export async function listStagedAugmentations({ status, task_name, limit }: JsonObject = {}) {
  const search = new URLSearchParams();
  if (status) search.set("status", status);
  if (task_name) search.set("task_name", task_name);
  if (limit != null) search.set("limit", String(limit));
  return api(`/admin/staged-augmentations${search.toString() ? `?${search}` : ""}`);
}

export async function approveStagedAugmentation(rowId: string | number, payload: JsonObject = {}) {
  return api(`/admin/staged-augmentations/${encodeURIComponent(rowId)}/approve`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function rejectStagedAugmentation(rowId: string | number) {
  return api(`/admin/staged-augmentations/${encodeURIComponent(rowId)}/reject`, {
    method: "POST",
  });
}

export async function dismissPlotNeighbor(itemId: string | number, neighborId: string | number) {
  return api(
    `/library/neighbors/${encodeURIComponent(itemId)}/${encodeURIComponent(neighborId)}/dismiss`,
    { method: "POST" },
  );
}

export async function getKnowledgeOpsSummary() {
  return api("/admin/knowledge-ops/summary");
}

export async function getKnowledgeOpsTrickplay() {
  return api("/admin/knowledge-ops/trickplay");
}

export async function setKnowledgeOpsTrickplay(enabled: boolean) {
  return api("/admin/knowledge-ops/trickplay", {
    method: "PUT",
    body: JSON.stringify({ enabled: Boolean(enabled) }),
  });
}

export async function getKnowledgeOpsFunnel({ min_hit_count }: JsonObject = {}) {
  const search = new URLSearchParams();
  if (min_hit_count != null) search.set("min_hit_count", String(min_hit_count));
  return api(`/admin/knowledge-ops/funnel${search.toString() ? `?${search}` : ""}`);
}

export async function getKnowledgeOpsTaxonomyRegistry() {
  return api("/admin/knowledge-ops/taxonomy-registry");
}

export async function getKnowledgeOpsTelemetryTrend({ days }: JsonObject = {}) {
  const search = new URLSearchParams();
  if (days != null) search.set("days", String(days));
  return api(`/admin/knowledge-ops/telemetry/trend${search.toString() ? `?${search}` : ""}`);
}

export async function getKnowledgeOpsTelemetryTopEvents({
  event_type,
  entity_type,
  limit,
}: JsonObject = {}) {
  const search = new URLSearchParams();
  if (event_type) search.set("event_type", event_type);
  if (entity_type) search.set("entity_type", entity_type);
  if (limit != null) search.set("limit", String(limit));
  return api(`/admin/knowledge-ops/telemetry/top-events${search.toString() ? `?${search}` : ""}`);
}

export async function getKnowledgeOpsStagedAggregates() {
  return api("/admin/knowledge-ops/staged-aggregates");
}

export async function updateMediaIssue(issueId: string, payload: JsonObject) {
  return api(`/media-issues/${encodeURIComponent(issueId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function repairMediaIssue(issueId: string) {
  return api(`/media-issues/${encodeURIComponent(issueId)}/repair`, { method: "POST" });
}

export async function getEngagementSummary() {
  return api("/engagement/summary");
}

export async function getJourneyExploration() {
  return api("/journey/exploration");
}

export async function postCourseProgress(
  listId: string,
  { position = 0, completed = false }: JsonObject = {},
) {
  return api(`/engagement/courses/${encodeURIComponent(listId)}/progress`, {
    method: "POST",
    body: JSON.stringify({ position, completed }),
  });
}

export async function startCourseSyllabus(listId: string) {
  return api(`/syllabus/courses/${encodeURIComponent(listId)}`, { method: "POST" });
}

export async function getCourseSyllabus(listId: string) {
  return api(`/syllabus/courses/${encodeURIComponent(listId)}`);
}

export async function updateSyllabusSession(sessionId: string, payload: JsonObject = {}) {
  return api(`/syllabus/sessions/${encodeURIComponent(sessionId)}`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function getTasteProfile() {
  return api("/taste");
}

export async function patchTasteProfile(clusters: JsParam[]) {
  return api("/taste", {
    method: "PATCH",
    body: JSON.stringify({ clusters }),
  });
}

export async function deleteTasteCluster(clusterTag: string) {
  return api(`/taste/${encodeURIComponent(clusterTag)}`, { method: "DELETE" });
}

export async function submitTasteQuiz({ likes = [], dislikes = [] }: JsonObject = {}) {
  return api("/taste/quiz", {
    method: "POST",
    body: JSON.stringify({ likes, dislikes }),
  });
}

export async function getPickForMeFeed({ limit = 8 }: JsonObject = {}) {
  const search = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/pick-for-me?${search}`);
}

/** Matches Plex Continue Watching's on-deck window (projectionist.library.feeds.EXPLORE_RAIL_LIMIT). */
export const EXPLORE_RAIL_LIMIT = 50;

/** One unwatched library title for Surprise me / tonight's pick. */
export async function getLibraryQuickPick({
  runtime = "any",
  mood = "",
}: { runtime?: PickRuntime; mood?: PickMood } = {}) {
  const query = pickQuery(runtime, mood);
  return api(`/library/quick-pick${query ? `?${query}` : ""}`);
}

export async function getPersonaUiCopy() {
  return api<{ typing_phrases?: string[] }>("/persona/ui-copy");
}

/** Single Explore home payload (rails + pulse). Prefer over per-rail fetches. */
export async function getExploreHub({
  limit = EXPLORE_RAIL_LIMIT,
  refresh = false,
}: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (refresh) params.set("refresh", "true");
  return api<ExploreHubPayload>(`/library/feeds/hub?${params}`);
}

export async function syllabusPublishHandoff(
  listId: string,
  { confirm = false, target = "plex" }: JsonObject = {},
) {
  return api(`/syllabus/courses/${encodeURIComponent(listId)}/publish-handoff`, {
    method: "POST",
    body: JSON.stringify({ confirm, target }),
  });
}

export async function anniversaryLiveStarter({ confirm = false, motifHint = "" }: JsonObject = {}) {
  return api("/admin/live-channels/anniversary-starter", {
    method: "POST",
    body: JSON.stringify({ confirm, motif_hint: motifHint }),
  });
}

export async function downloadAdminBackupSnapshot() {
  const response = await fetch("/api/admin/backup/snapshot", {
    credentials: "include",
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Backup failed (${response.status})`);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = /filename="([^"]+)"/.exec(disposition);
  return { blob, filename: match?.[1] || "projectionist-snapshot.zip" };
}

/** Owner-only: review a Youth-flagged account's memory notes (fail-closed on the server). */
export async function getUserMemory(userId: string) {
  return api(`/users/${encodeURIComponent(userId)}/memory`);
}

/** Owner-only: list recent reversible grooming actions for the undo UI. */
export async function listGroomingActions({ limit = 20 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/admin/grooming/actions?${params}`);
}

/** Owner-only: undo (restore) a destructive grooming action by id. */
export async function undoGroomingAction(actionId: string) {
  return api(`/admin/grooming/actions/${encodeURIComponent(actionId)}/undo`, {
    method: "POST",
  });
}

/** Owner-only: latest weekly in-app digest snapshot plus recent history. */
export async function getWeeklyDigest({ limit = 8 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/admin/weekly-digest?${params}`);
}

/** Household: read-only Live Channels guide snapshot (empty-safe when off). */
export async function getLiveChannelsOnNow() {
  return api("/live-channels/on-now");
}

/** Household: wider channel × time guide for `/live` EPG (1–12 hours). */
export async function getLiveChannelsGuide({ hours = 6, timeoutMs = 8000 }: JsonObject = {}) {
  const params = new URLSearchParams({ hours: String(hours) });
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await api(`/live-channels/guide?${params}`, { signal: controller.signal });
  } catch (err) {
    if (err instanceof Error && err.name === "AbortError") {
      const error = new Error("The guide is taking too long.");
      error.name = "TimeoutError";
      throw error;
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

/** Household: warm + start-over a station before Projectionist playback. */
export async function tuneLiveChannel(channelId: string) {
  return api("/live-channels/tune", {
    method: "POST",
    body: JSON.stringify({ channel_id: String(channelId || "") }),
  });
}

/** Antenna: give the tuner back when this viewer stops watching (idempotent). */
export async function leaveAntennaStream(streamId: string, token: string) {
  return api(`/live-ota/streams/${encodeURIComponent(streamId)}/leave`, {
    method: "POST",
    body: JSON.stringify({ token }),
    keepalive: true,
  });
}

/* ── Admin · Live · Antenna (owner) ─────────────────────────────────────── */

export async function getAntennaTuners() {
  return api("/admin/live-ota/tuners");
}

export async function adoptAntennaTuner(body: {
  address?: string;
  driver?: "" | "hdhomerun" | "hdhr_compatible" | "m3u" | "tvheadend";
  lineup_url?: string;
  epg_url?: string;
  name?: string;
  username?: string;
  password?: string;
}) {
  return api("/admin/live-ota/tuners", { method: "POST", body: JSON.stringify(body) });
}

export async function patchAntennaTuner(
  tunerId: string,
  body: { name?: string; enabled?: boolean },
) {
  return api(`/admin/live-ota/tuners/${encodeURIComponent(tunerId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export async function removeAntennaTuner(tunerId: string) {
  return api(`/admin/live-ota/tuners/${encodeURIComponent(tunerId)}`, { method: "DELETE" });
}

export async function startAntennaScan(tunerId: string) {
  return api(`/admin/live-ota/tuners/${encodeURIComponent(tunerId)}/scan`, { method: "POST" });
}

export async function getAntennaScan(tunerId: string) {
  return api(`/admin/live-ota/tuners/${encodeURIComponent(tunerId)}/scan`);
}

export async function getAntennaChannels() {
  return api("/admin/live-ota/channels");
}

export async function patchAntennaChannels(
  edits: {
    id: string;
    enabled?: boolean;
    name?: string;
    display_number?: string;
    logo_url?: string;
  }[],
) {
  return api("/admin/live-ota/channels", { method: "PATCH", body: JSON.stringify(edits) });
}

export async function getAntennaStreams() {
  return api("/admin/live-ota/streams");
}

/** Upload an antenna channel logo (PNG, JPEG, GIF or WebP, up to 512 KB). */
export async function uploadAntennaLogo(channelId: string, file: File) {
  const body = new FormData();
  body.append("file", file);
  const response = await fetch(
    `${API}/admin/live-ota/channels/${encodeURIComponent(channelId)}/logo`,
    {
      method: "POST",
      credentials: "include",
      body,
    },
  );
  if (!response.ok) {
    const text = await response.text();
    throwApiError(text, response.statusText, response.status);
  }
  return (await response.json()) as { ok: boolean; logo_src: string };
}

export async function stopAntennaStream(streamId: string) {
  return api(`/admin/live-ota/streams/${encodeURIComponent(streamId)}`, { method: "DELETE" });
}

/** Live guide tuner strip (members): tuner use and guide depth, never viewer names. */
export async function getLiveTuners() {
  return api("/live/tuners");
}

/** Admin tuner card: online, last seen, firmware update, live slots and signal. */
export async function getAntennaHealth() {
  return api("/admin/live-ota/health");
}

export async function checkAntennaTuner(tunerId: string) {
  return api(`/admin/live-ota/tuners/${encodeURIComponent(tunerId)}/check`, { method: "POST" });
}

export async function startAntennaDiscovery(body: { methods?: string[]; cidrs?: string[] } = {}) {
  return api("/admin/live-ota/discover", { method: "POST", body: JSON.stringify(body) });
}

export async function getAntennaDiscovery(jobId: string) {
  return api(`/admin/live-ota/discover/${encodeURIComponent(jobId)}`);
}

export async function getAntennaSettings() {
  return api("/admin/live-ota/settings");
}

export async function patchAntennaSettings(body: JsonObject) {
  return api("/admin/live-ota/settings", { method: "PATCH", body: JSON.stringify(body) });
}

/* Admin · Live · Antenna · guide sources (Schedules Direct, HDHomeRun guide, XMLTV). */

export type AntennaGuideProviderBody = {
  kind: "schedules_direct" | "hdhomerun" | "xmltv_url" | "xmltv_file";
  name?: string;
  url?: string;
  username?: string;
  password?: string;
  postal_code?: string;
  country?: string;
  lineup?: string;
  lineup_name?: string;
  path?: string;
};

export async function getAntennaGuideProviders() {
  return api("/admin/live-ota/guide/providers");
}

export async function addAntennaGuideProvider(body: AntennaGuideProviderBody) {
  return api("/admin/live-ota/guide/providers", { method: "POST", body: JSON.stringify(body) });
}

/** Upload an XMLTV file (.xml or .xml.gz) as a guide source. */
export async function uploadAntennaGuideFile(file: Blob, name = "") {
  const query = name ? `?name=${encodeURIComponent(name)}` : "";
  return api(`/admin/live-ota/guide/providers/xmltv-file${query}`, {
    method: "POST",
    body: file,
    headers: { "Content-Type": "application/octet-stream" },
  });
}

export async function patchAntennaGuideProvider(providerId: string, body: JsonObject) {
  return api(`/admin/live-ota/guide/providers/${encodeURIComponent(providerId)}`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });
}

export async function removeAntennaGuideProvider(providerId: string) {
  return api(`/admin/live-ota/guide/providers/${encodeURIComponent(providerId)}`, {
    method: "DELETE",
  });
}

/** Antenna lineups for a postal code, before the Schedules Direct source is saved. */
export async function findSchedulesDirectLineups(body: {
  username?: string;
  password?: string;
  postal_code: string;
  country?: string;
}) {
  return api("/admin/live-ota/guide/providers/schedules-direct/lineups", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function refreshAntennaGuide(providerId?: string) {
  return api("/admin/live-ota/guide/refresh", {
    method: "POST",
    body: JSON.stringify(providerId ? { provider_id: providerId } : {}),
  });
}

export async function getAntennaGuideRefresh() {
  return api("/admin/live-ota/guide/refresh");
}

export async function getAntennaGuideMatches() {
  return api("/admin/live-ota/guide/matches");
}

export async function setAntennaGuideMatch(body: {
  channel_id: string;
  provider_id: string;
  guide_channel_id?: string | null;
  reset?: boolean;
}) {
  return api("/admin/live-ota/guide/matches", { method: "PUT", body: JSON.stringify(body) });
}

/** Ask the overnight copy pass to prepare this title. Does not start an encode. */
export async function requestPreparedCopy(ratingKey: string) {
  return api("/playback/copies/requests", {
    method: "POST",
    body: JSON.stringify({ rating_key: String(ratingKey || "") }),
  });
}

/** Household: start an in-app library HLS session (movie / episode / show key). */
export async function startLibraryPlayback(
  ratingKey: string,
  { startOver = false, rec = "", profile = null, parentSessionId = "" }: JsonObject = {},
) {
  return api("/library/playback/start", {
    method: "POST",
    body: JSON.stringify({
      rating_key: String(ratingKey || ""),
      start_over: Boolean(startOver),
      ...(rec ? { rec: String(rec) } : {}),
      // The engine session this play is replacing, so the server counts one play.
      ...(parentSessionId ? { parent_session_id: String(parentSessionId) } : {}),
      ...(profile ? { profile } : {}),
    }),
  });
}

/** Engine session. The web uses this only when Play through Projectionist is on.
 * Calling it is the opt-in. Clients that omit `engine_opt_in` stay on the library path.
 */
export async function openEnginePlayback(
  ratingKey: string,
  { profile = null, startOver = false, preroll = false }: JsonObject = {},
) {
  return api("/playback/sessions", {
    method: "POST",
    body: JSON.stringify({
      rating_key: String(ratingKey || ""),
      profile: profile || "safari",
      start_over: Boolean(startOver),
      engine_opt_in: true,
      preroll: Boolean(preroll),
    }),
  });
}

/** A title someone may play next: the server wakes the disk it is on. Opens nothing. */
export async function preparePlayback(ratingKey: string) {
  return api("/playback/prepare", {
    method: "POST",
    body: JSON.stringify({ rating_key: String(ratingKey || "") }),
  });
}

/** Native Play: this player can't play the media (decode or parse error); the session moves down its chain. */
export async function failNativePlayback(sessionId: string, positionMs: number, reason: string) {
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}/failed`, {
    method: "POST",
    body: JSON.stringify({
      position_ms: Math.max(0, Math.floor(Number(positionMs) || 0)),
      reason: String(reason || "media_error").slice(0, 64),
    }),
  });
}

/** Native Play session transport (capabilities.native_play); see lib/playbackSession. */
export const nativePlaybackTransport = {
  post: (path: string, body: Record<string, unknown> = {}) =>
    api(path, { method: "POST", body: JSON.stringify(body) }),
  get: (path: string) => api(path),
};

/** Player log. Best effort: callers drop a failed post. */
export async function postPlayEvents(events: JsonObject[]) {
  return api("/playback/events", {
    method: "POST",
    body: JSON.stringify({ events }),
  });
}

/** Sends the log while the page is closing. Returns false when the browser refused it. */
export function beaconPlayEvents(events: JsonObject[]): boolean {
  try {
    if (typeof navigator === "undefined" || typeof navigator.sendBeacon !== "function")
      return false;
    const body = new Blob([JSON.stringify({ events })], { type: "application/json" });
    return navigator.sendBeacon(`${API}/playback/events`, body);
  } catch {
    return false;
  }
}

export async function getWarmupLines() {
  return api("/playback/warmup-lines");
}

export async function readEnginePlayback(sessionId: string, { handoff = false }: JsonObject = {}) {
  const query = handoff ? "?handoff=true" : "";
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}${query}`);
}

export async function progressEnginePlayback(sessionId: string, payload: JsonObject) {
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}/progress`, {
    method: "POST",
    body: JSON.stringify({
      time_ms: Math.max(0, Math.floor(Number(payload?.time_ms) || 0)),
      duration_ms: Math.max(0, Math.floor(Number(payload?.duration_ms) || 0)),
      ...(payload?.state ? { state: String(payload.state).slice(0, 16) } : {}),
    }),
  });
}

/** Tell the server whether a try showed a picture. A miss is not tried again. */
export async function reportEngineFirstFrame(sessionId: string, arrived: boolean) {
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}/first-frame`, {
    method: "POST",
    body: JSON.stringify({ arrived: Boolean(arrived) }),
  });
}

/**
 * Close a session, saving the last position when one is given. One keepalive request:
 * the page may be unloading, so nothing can wait for an earlier reply.
 */
export async function stopEnginePlayback(
  sessionId: string,
  {
    reason = "",
    time_ms,
    duration_ms,
  }: { reason?: string; time_ms?: number; duration_ms?: number } = {},
) {
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}/stop`, {
    method: "POST",
    keepalive: true,
    body: JSON.stringify({
      ...(reason ? { reason: String(reason).slice(0, 500) } : {}),
      ...(time_ms == null
        ? {}
        : {
            time_ms: Math.max(0, Math.floor(Number(time_ms) || 0)),
            duration_ms: Math.max(0, Math.floor(Number(duration_ms) || 0)),
          }),
    }),
  });
}

export async function getPlaybackThumbs(sessionId: string) {
  return api(`/playback/${encodeURIComponent(sessionId)}/thumbs`);
}

/** Switch playback quality on an engine session at the current playhead offset. */
export async function setEnginePlaybackQuality(
  sessionId: string,
  { quality = "original", offsetMs = 0 }: { quality?: string; offsetMs?: number } = {},
) {
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}/quality`, {
    method: "POST",
    body: JSON.stringify({
      quality: String(quality || "original"),
      offset_ms: Math.max(0, Math.floor(Number(offsetMs) || 0)),
    }),
  });
}

/** Select an audio track on an active engine session (starts on-demand transcode if needed). */
export async function setEnginePlaybackAudio(
  sessionId: string,
  { audioStreamId, offsetMs = null }: { audioStreamId: string; offsetMs?: number | null },
) {
  return api(`/playback/sessions/${encodeURIComponent(sessionId)}/audio`, {
    method: "POST",
    body: JSON.stringify({
      audio_stream_id: String(audioStreamId || "").trim(),
      ...(offsetMs == null ? {} : { offset_ms: Math.max(0, Math.floor(offsetMs)) }),
    }),
  });
}

export async function putPlayThroughProjectionist(enabled: boolean) {
  return api("/playback/engine-setting", {
    method: "PUT",
    body: JSON.stringify({ play_through_projectionist: Boolean(enabled) }),
  });
}

/** Owner quality ceiling. Default is 1080p. */
export async function getQualityCeiling() {
  return api("/playback/quality-ceiling");
}

export async function putQualityCeiling(qualityCeiling: string) {
  return api("/playback/quality-ceiling", {
    method: "PUT",
    body: JSON.stringify({ quality_ceiling: String(qualityCeiling || "") }),
  });
}

export async function getAdminPreroll() {
  return api("/admin/preroll");
}

export async function putAdminPreroll(body: Record<string, unknown>) {
  return api("/admin/preroll", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

/** Owner: how playback is going per client and which titles fell back most. */
export async function getPlaybackReport(days = 7) {
  return api<import("../lib/playbackReport").PlaybackReport>(
    `/admin/playback/report?days=${encodeURIComponent(String(days))}`,
  );
}

/** Queue one 1080p copy on the existing overnight path. Does not encode the library. */
export async function queueQualityCopy(ratingKey: string) {
  return api("/playback/quality-target/copy", {
    method: "POST",
    body: JSON.stringify({ rating_key: String(ratingKey || "") }),
  });
}

/** The title is replaced, so it leaves the above-target list. */
export async function markQualityTargetReplaced(ratingKey: string) {
  return api("/playback/quality-target/replaced", {
    method: "POST",
    body: JSON.stringify({ rating_key: String(ratingKey || "") }),
  });
}

/** Owner: the address people use when they are away from home. Empty clears it. */
export async function putPublicBaseUrl(publicBaseUrl: string) {
  return api("/network/public-base-url", {
    method: "PUT",
    body: JSON.stringify({ public_base_url: String(publicBaseUrl || "") }),
  });
}

export type ProxyKind = "none" | "cloudflare" | "forwarded";
export type ProxySettings = {
  kind: ProxyKind;
  addresses: string[];
  from_env: boolean;
  unrecognised: { address: string; kind: ProxyKind; shared?: boolean } | null;
};

/** Owner: the proxy in front of Projectionist, so visitors behind it are told apart. */
export async function getProxySettings() {
  return api<ProxySettings>("/network/proxy");
}

export async function putProxySettings(kind: ProxyKind, addresses: string[]) {
  return api<ProxySettings>("/network/proxy", {
    method: "PUT",
    body: JSON.stringify({ kind, addresses }),
  });
}

export async function getPlayabilityReport(options: { view?: "progress" } = {}) {
  const suffix = options.view === "progress" ? "?view=progress" : "";
  return api(`/playback/playability${suffix}`);
}

/** One page of title rows for a profile and tier. The poll does not use this. */
export async function getPlayabilityTitles(profile: string, tier: string, offset = 0) {
  const query = new URLSearchParams({
    profile,
    tier,
    limit: "40",
    offset: String(Math.max(0, Math.floor(offset) || 0)),
  });
  return api(`/playback/playability?${query}`);
}

/** Dry-run the library. `profile` is this browser's codec answer, when we have one. */
export async function getAheadOfTimeCopies() {
  return api("/playback/copies");
}

export async function saveAheadOfTimeCopies(overnight: boolean, budgetGib: number) {
  return api("/playback/copies", {
    method: "PUT",
    body: JSON.stringify({
      overnight: Boolean(overnight),
      budget_gib: Number(budgetGib) || 0,
    }),
  });
}

export async function removeAheadOfTimeCopy(ratingKey: string) {
  return api(`/playback/copies/${encodeURIComponent(ratingKey)}`, { method: "DELETE" });
}

export async function refreshPlayabilityReport(profile: JsonObject | null = null) {
  return api("/playback/playability", {
    method: "POST",
    body: JSON.stringify(profile ? { profile } : {}),
  });
}

export async function seekLibraryPlayback(sessionId: string, offsetMs: number) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/seek`, {
    method: "POST",
    body: JSON.stringify({ offset_ms: Math.max(0, Math.floor(Number(offsetMs) || 0)) }),
  });
}

export async function pingLibraryPlayback(sessionId: string) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/ping`, { method: "POST" });
}

/** Restart the Plex transcode with a chosen quality ceiling at the current offset. */
export async function setLibraryPlaybackQuality(
  sessionId: string,
  { quality = "original", offsetMs = 0 }: { quality?: string; offsetMs?: number } = {},
) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/quality`, {
    method: "POST",
    body: JSON.stringify({
      quality: String(quality || "original"),
      offset_ms: Math.max(0, Math.floor(Number(offsetMs) || 0)),
    }),
  });
}

/** Restart the Plex transcode with a burn-in stream, or Off (`subtitles=none`). */
export async function setLibraryPlaybackSubtitles(
  sessionId: string,
  { subtitleStreamId = null, offsetMs = 0 }: JsonObject = {},
) {
  const raw = subtitleStreamId == null ? "" : String(subtitleStreamId).trim();
  return api(`/library/playback/${encodeURIComponent(sessionId)}/subtitles`, {
    method: "POST",
    body: JSON.stringify({
      subtitle_stream_id: raw || null,
      offset_ms: Math.max(0, Math.floor(Number(offsetMs) || 0)),
    }),
  });
}

/** Switch Plex audio stream on the active media part and restart transcode at offsetMs. */
export async function setLibraryPlaybackAudio(
  sessionId: string,
  { audioStreamId, offsetMs = 0 }: { audioStreamId: string; offsetMs?: number },
) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/audio`, {
    method: "POST",
    body: JSON.stringify({
      audio_stream_id: String(audioStreamId || "").trim(),
      offset_ms: Math.max(0, Math.floor(Number(offsetMs) || 0)),
    }),
  });
}

export async function progressLibraryPlayback(sessionId: string, payload: JsonObject) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/progress`, {
    method: "POST",
    body: JSON.stringify({
      state: String(payload?.state || "playing"),
      time_ms: Math.max(0, Math.floor(Number(payload?.time_ms) || 0)),
      duration_ms: Math.max(0, Math.floor(Number(payload?.duration_ms) || 0)),
    }),
  });
}

export async function stopLibraryPlayback(sessionId: string, payload: JsonObject = {}) {
  return api(`/library/playback/${encodeURIComponent(sessionId)}/stop`, {
    method: "POST",
    keepalive: true,
    body: JSON.stringify({
      time_ms:
        payload.time_ms == null ? undefined : Math.max(0, Math.floor(Number(payload.time_ms) || 0)),
      duration_ms:
        payload.duration_ms == null
          ? undefined
          : Math.max(0, Math.floor(Number(payload.duration_ms) || 0)),
    }),
  });
}

/** Independent preroll bumper for this browser (204 → null when none). */
export async function fetchNextPreroll(context: string = "movie") {
  const params = new URLSearchParams({ context: String(context || "movie") });
  return api(`/preroll/next?${params}`);
}

/** Weather Channel cable experience (Open-Meteo egress + optional local muzak). */
export async function getLiveWeatherChannel() {
  return api("/live/weather");
}

/** Open-Meteo place search (ZIP, city/state, or city/country). */
export async function searchWeatherPlaces(query: string) {
  const params = new URLSearchParams({ q: String(query || "").trim() });
  return api(`/weather/places?${params}`);
}

/** Owner folder browser rooted at container-visible media mounts. */
export async function browseLiveMedia(path: string = "") {
  const params = new URLSearchParams();
  const cleaned = String(path || "").trim();
  if (cleaned) params.set("path", cleaned);
  const suffix = params.toString() ? `?${params}` : "";
  return api(`/admin/live/media-browser${suffix}`);
}

/** Save the Weather Channel music folder (empty clears it). */
export async function saveLiveMuzakFolder(path: string) {
  return api("/admin/live/muzak-folder", {
    method: "PUT",
    body: JSON.stringify({ path: String(path || "") }),
  });
}

/** Owner-only Weather Channel narration status, voice choices, and script previews. */
export async function getLiveWeatherAdmin() {
  return api("/admin/live/weather");
}

/** Save Weather narration / voice / Windy key. Enabling narration starts the one-time voice download. */
export async function saveLiveWeatherAdmin(body: Record<string, unknown>) {
  return api("/admin/live/weather", {
    method: "PUT",
    body: JSON.stringify(body),
  });
}

/** Owner-only: assemble and store the digest for the current week on demand. */
export async function generateWeeklyDigest() {
  return api("/admin/weekly-digest/generate", { method: "POST" });
}

export async function getWeeklyDigestStatus() {
  return api("/admin/weekly-digest/status");
}

export async function cancelWeeklyDigest() {
  return api("/admin/weekly-digest/cancel", { method: "POST" });
}

/** Owner-only: rebuild each member’s weekly For you rail. */
export async function generateWeeklyRail() {
  return api("/admin/weekly-rail/generate", { method: "POST" });
}

export async function getWeeklyRailStatus() {
  return api("/admin/weekly-rail/status");
}

export async function cancelWeeklyRail() {
  return api("/admin/weekly-rail/cancel", { method: "POST" });
}

/** Dry-run how a title would play. No file paths. */
export async function getPlaybackPlan(ratingKey: string, profile = "chrome") {
  const search = new URLSearchParams({
    rating_key: String(ratingKey || ""),
    profile: String(profile || "chrome"),
  });
  return api(`/playback/plan?${search}`);
}

/** Owner request-timing snapshot. */
export async function getAdminRuntime() {
  return api("/admin/runtime");
}

/** Owner watch-ledger health. No titles. */
export async function getWatchTrackerStatus() {
  return api("/admin/watch-tracker/status");
}

/** Refresh Plex account links on the watch ledger. */
export async function repairWatchIdentities() {
  return api("/admin/watch-tracker/repair-identities", { method: "POST" });
}

/** Radarr and Sonarr misses still waiting for a repair. */
export async function getRematchRepairs() {
  return api("/admin/rematch/repairs");
}

/** Buffered run events across scheduled tasks. */
export async function getAllScheduledTaskLogs({ after_seq = 0, limit = 200 }: JsonObject = {}) {
  const search = new URLSearchParams({
    after_seq: String(after_seq || 0),
    limit: String(limit || 200),
  });
  return api(`/admin/scheduled-tasks-log?${search}`);
}

export async function getPersonas() {
  return api("/personas");
}

export async function createPersona(data: JsonObject) {
  return api("/personas", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updatePersona(id: string, data: JsonObject) {
  return api(`/personas/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function deletePersona(id: string) {
  return api(`/personas/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
}

export async function setDefaultPersona(id: string) {
  return api(`/personas/${encodeURIComponent(id)}/default`, {
    method: "PUT",
  });
}

export async function getTypingPhrases() {
  return api("/persona/typing-phrases");
}

export async function listJobs() {
  return api<Job[]>("/jobs");
}

export async function sendChat(
  message: string | JsonObject,
  lensId?: string,
  {
    timeoutMs = CHAT_TIMEOUT_MS,
    sessionId: explicitSessionId,
    personaId,
    context,
  }: {
    timeoutMs?: number;
    sessionId?: string;
    personaId?: string;
    context?: ChatPageContext | null;
  } = {},
) {
  const body: JsonObject = { message, session_id: explicitSessionId || sessionId() };
  if (lensId) body.lens_id = lensId;
  if (personaId) body.persona_id = personaId;
  if (context && context.type && context.id) body.context = context;
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await api("/chat", {
      method: "POST",
      body: JSON.stringify(body),
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timeout);
  }
}

/**
 * Stream chat via POST /api/chat/stream (SSE). Native EventSource cannot POST —
 * this uses fetch + a body reader and must not fall back to EventSource.
 *
 * @param {string} message
 * @param {object} options
 * @param {string}   [options.sessionId]
 * @param {string}   [options.personaId]
 * @param {function} [options.onToken]    - ({content}) per text token
 * @param {function} [options.onToolCall] - ({name, status, args?, summary?}) on tool start/complete
 * @param {function} [options.onDone]     - (fullPayload) when finished
 * @param {function} [options.onError]    - ({error}) on stream error
 * @param {AbortSignal} [options.signal]  - abort controller signal
 */
export async function sendChatStream(
  message: string | JsonObject,
  {
    sessionId: sid,
    personaId,
    context,
    onToken,
    onToolCall,
    onDone,
    onError,
    signal,
  }: {
    sessionId?: string;
    personaId?: string;
    context?: ChatPageContext | null;
    onToken?: (payload: JsonObject) => void;
    onToolCall?: (payload: JsonObject) => void;
    onDone?: (payload: JsonObject) => void;
    onError?: (payload: JsonObject) => void;
    signal?: AbortSignal;
  } = {},
) {
  const body: JsonObject = { message, session_id: sid || sessionId() };
  if (personaId) body.persona_id = personaId;
  if (context && context.type && context.id) body.context = context;

  let response: Response;
  try {
    response = await fetch(`${API}/chat/stream`, {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (!signal?.aborted) noteServerTrouble();
    throw error;
  }

  if (!response.ok) {
    if (isFrontDoorRefusal(response)) noteServerTrouble();
    const text = await response.text().catch(() => "");
    throw new Error(parseApiErrorBody(text, response.statusText, response.status));
  }

  const reader = response.body?.getReader();
  if (!reader) {
    onError?.({ error: "The response could not be read." });
    return;
  }
  const decoder = new TextDecoder();
  let buffer = "";
  let currentEvent = "message";
  // A stream that closes without `done` or `error` (proxy cut, server crash
  // after a tool side effect) must not leave a blank assistant bubble.
  let sawTerminalEvent = false;

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });

    for (;;) {
      const nlIndex = buffer.indexOf("\n");
      if (nlIndex === -1) break;
      const line = buffer.slice(0, nlIndex).trimEnd();
      buffer = buffer.slice(nlIndex + 1);

      if (line.startsWith("event:")) {
        currentEvent = line.slice(6).trim();
        continue;
      }
      if (!line.startsWith("data:")) {
        currentEvent = "message";
        continue;
      }
      const raw = line.slice(5).trim();
      if (!raw) continue;

      let parsed;
      try {
        parsed = JSON.parse(raw);
      } catch {
        continue;
      }

      switch (currentEvent) {
        case "token":
          onToken?.(parsed);
          break;
        case "tool_call":
          onToolCall?.(parsed);
          break;
        case "done":
          sawTerminalEvent = true;
          onDone?.(parsed);
          break;
        case "error":
          sawTerminalEvent = true;
          onError?.(parsed);
          break;
        default:
          break;
      }
      currentEvent = "message";
    }
  }

  if (!sawTerminalEvent && !signal?.aborted) {
    onError?.({
      error:
        "The response stopped before it finished. If you asked me to create or change something, " +
        "check whether it went through before retrying.",
    });
  }
}

export function relativeTime(timestamp: number) {
  const seconds = Math.floor(Date.now() / 1000 - timestamp);
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  return `${days}d ago`;
}

export { agentPulseTitle, resolveAgentPulse } from "../lib/agentPulse.js";

export const LLM_PROVIDER_DEFAULTS = {
  openai: "https://api.openai.com/v1",
  anthropic: "https://api.anthropic.com",
  gemini: "https://generativelanguage.googleapis.com/v1beta/openai",
  groq: "https://api.groq.com/openai/v1",
  mistral: "https://api.mistral.ai/v1",
  together: "https://api.together.xyz/v1",
  deepseek: "https://api.deepseek.com/v1",
  ollama: "http://localhost:11434/v1",
  openrouter: "https://openrouter.ai/api/v1",
  custom_openai_compatible: "",
  openai_compatible: "https://api.openai.com/v1",
};

export const LLM_MODEL_DEFAULTS: Record<string, string> = {
  openai: "gpt-4o-mini",
  anthropic: "claude-sonnet-4-6",
  gemini: "gemini-2.0-flash",
  groq: "llama-3.3-70b-versatile",
  mistral: "mistral-small-latest",
  together: "meta-llama/Llama-3.3-70B-Instruct-Turbo",
  deepseek: "deepseek-chat",
  ollama: "llama3",
  openrouter: "openai/gpt-4o-mini",
  custom_openai_compatible: "gpt-4o-mini",
  openai_compatible: "gpt-4o-mini",
};

export const ANTHROPIC_MODEL_OPTIONS = [
  "claude-sonnet-4-6",
  "claude-sonnet-4-20250514",
  "claude-sonnet-4-5-20250929",
  "claude-3-5-haiku-20241022",
  "claude-3-haiku-20240307",
  "claude-haiku-4-5",
];

const ANTHROPIC_MODEL_ALIASES: Record<string, string> = {
  "claude-sonnet-4": "claude-sonnet-4-6",
  "claude-sonnet-4-5": "claude-sonnet-4-5-20250929",
  "claude-sonnet-4-0": "claude-sonnet-4-6",
  "claude-3-5-sonnet": "claude-sonnet-4-6",
  "claude-3-5-sonnet-latest": "claude-sonnet-4-6",
  "claude-3-sonnet": "claude-sonnet-4-6",
  "claude-3-5-haiku": "claude-3-5-haiku-20241022",
  "claude-3-5-haiku-latest": "claude-3-5-haiku-20241022",
  "claude-3-haiku": "claude-3-haiku-20240307",
  "claude-3-haiku-latest": "claude-3-haiku-20240307",
  "claude-haiku-4-5-20251001": "claude-haiku-4-5",
};

const DEPRECATED_ANTHROPIC_MODELS: Record<string, string> = {
  "claude-3-5-sonnet-20241022": "claude-sonnet-4-6",
  "claude-3-5-sonnet-20240620": "claude-sonnet-4-6",
  "claude-3-opus-20240229": "claude-sonnet-4-6",
};

const ANTHROPIC_DATED_MODEL = /^claude-[a-z0-9.-]+-\d{8}$/i;

const OPENAI_MODEL_PREFIXES = ["gpt-", "o1", "o3", "o4", "text-embedding", "chatgpt-"];

export function modelLooksOpenai(model: string) {
  const cleaned = String(model || "")
    .toLowerCase()
    .trim();
  return OPENAI_MODEL_PREFIXES.some((prefix) => cleaned.startsWith(prefix));
}

export function modelLooksAnthropic(model: string) {
  return String(model || "")
    .toLowerCase()
    .trim()
    .startsWith("claude");
}

export function normalizeAnthropicModel(model: string) {
  const defaultModel = LLM_MODEL_DEFAULTS.anthropic;
  const cleaned = String(model || "").trim();
  if (!cleaned) return defaultModel;
  if (modelLooksOpenai(cleaned)) return defaultModel;

  const lowered = cleaned.toLowerCase();
  if (ANTHROPIC_MODEL_ALIASES[lowered]) return ANTHROPIC_MODEL_ALIASES[lowered];
  if (DEPRECATED_ANTHROPIC_MODELS[lowered]) return DEPRECATED_ANTHROPIC_MODELS[lowered];
  if (lowered.endsWith("-latest")) return defaultModel;
  const known = ANTHROPIC_MODEL_OPTIONS.find((option) => option.toLowerCase() === lowered);
  if (known) return known;
  if (ANTHROPIC_DATED_MODEL.test(lowered)) return lowered;
  if (modelLooksAnthropic(lowered)) return defaultModel;
  return defaultModel;
}

export function resolveModelForProvider(provider: string, model: string) {
  const defaultModel = LLM_MODEL_DEFAULTS[provider] ?? LLM_MODEL_DEFAULTS.openai;
  const cleaned = String(model || "").trim();
  if (!cleaned) return defaultModel;
  if (provider === "anthropic") return normalizeAnthropicModel(cleaned);
  if (
    ["openai", "openai_compatible", "custom_openai_compatible"].includes(provider) &&
    modelLooksAnthropic(cleaned)
  ) {
    return LLM_MODEL_DEFAULTS.openai;
  }
  return cleaned;
}

export const LLM_PROVIDER_OPTIONS = [
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic (Claude)" },
  { value: "gemini", label: "Google Gemini" },
  { value: "groq", label: "Groq" },
  { value: "mistral", label: "Mistral" },
  { value: "together", label: "Together AI" },
  { value: "deepseek", label: "DeepSeek" },
  { value: "openrouter", label: "OpenRouter" },
  { value: "ollama", label: "Ollama (local)" },
  { value: "custom_openai_compatible", label: "Custom OpenAI-compatible" },
];

export const WIZARD_STEPS = ["identity_seed", "infrastructure", "dropdown_mapping"];

export const AUTO_CERTIFY_SERVICES = [
  "llm",
  "plex",
  "radarr",
  "sonarr",
  "tmdb",
  "fanart",
  "opensubtitles",
  "tautulli",
  "seerr",
];

export async function getWizardStatus() {
  return api("/setup/wizard");
}

export async function getActiveContext() {
  return api("/context/active");
}

export async function getLibraryStats() {
  return api("/library/stats");
}

/** Knowledge-depth coverage (% overview, motifs, keywords, neighbors, loglines). */
export async function getLibraryKnowledgeCoverage(options: JsonObject = {}) {
  return api("/library/knowledge-coverage", options);
}

/** Owner demand list: titles opened to an empty More Like This / Related / bridge shelf. */
export async function getKinshipMissList({ limit = 50, signal }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/kinship-miss?${params}`, signal ? { signal } : {});
}

export async function getLibraryOverview() {
  return api("/library/overview");
}

export async function getLibraryAggregate(
  groupBy: string,
  { mediaType, topExamples }: JsonObject = {},
) {
  const params = new URLSearchParams({ group_by: groupBy });
  if (mediaType === "movie" || mediaType === "show") params.set("media_type", mediaType);
  if (topExamples != null) params.set("top_examples", String(topExamples));
  return api(`/library/aggregate?${params}`);
}

export async function getLibraryHealth() {
  return api("/library/health");
}

export async function getExploreFeedRecentlyAddedEpisodes({
  limit = 12,
  days = 30,
  offset = 0,
}: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    days: String(days),
    offset: String(offset),
  });
  return api(`/library/feeds/recently-added-episodes?${params}`);
}

export async function getExploreFeedNewEpisodes({
  limit = 12,
  days = 30,
  offset = 0,
}: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    days: String(days),
    offset: String(offset),
  });
  return api(`/library/feeds/new-episodes?${params}`);
}

export async function getExploreFeedRecentlyAdded({
  limit = 12,
  days = 30,
  offset = 0,
  mediaType,
}: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    days: String(days),
    offset: String(offset),
  });
  if (mediaType) params.set("media_type", String(mediaType));
  return api(`/library/feeds/recently-added?${params}`);
}

export async function getExploreFeedRecentReleases({
  limit = 12,
  days = 90,
  offset = 0,
  mediaType,
}: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    days: String(days),
    offset: String(offset),
  });
  if (mediaType) params.set("media_type", String(mediaType));
  return api(`/library/feeds/recent-releases?${params}`);
}

export async function getExploreFeedOnThisDay({ limit = 12 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/on-this-day?${params}`);
}

export async function getExploreFeedDirectorSpotlight({ limit = 12 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/director-spotlight?${params}`);
}

export async function getExploreFeedGenreSpotlight({ limit = 12 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/genre-spotlight?${params}`);
}

export async function getExploreFeedSeasonalSpotlight({ limit = 12 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/seasonal-spotlight?${params}`);
}

export async function getExploreFeedRevisitThese({ limit = 20, idleDays = 60 }: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    idle_days: String(idleDays),
  });
  return api(`/library/feeds/revisit-these?${params}`);
}

export async function getExploreFeedContinueWatching({ limit = 12 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/continue-watching?${params}`);
}

export async function getExploreFeedUnfinished({ limit = 12, idleDays = 60 }: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    idle_days: String(idleDays),
  });
  return api(`/library/feeds/unfinished?${params}`);
}

export async function getExploreFeedAfterglow({ limit = 12, days = 14 }: JsonObject = {}) {
  const params = new URLSearchParams({
    limit: String(limit),
    days: String(days),
  });
  return api(`/library/feeds/afterglow?${params}`);
}

export async function getExploreFeedTonightTable({ limit = 3 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/tonight-table?${params}`);
}

export async function getExploreFeedForYou({ limit = 12 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/feeds/for-you?${params}`);
}

export async function getLibraryMotifs({ limit = 160 }: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/motifs?${params}`);
}

export async function getLibraryNeighbors(
  itemId: string | number,
  { mode = "similar", limit = 12 }: JsonObject = {},
) {
  const params = new URLSearchParams({
    mode: String(mode || "similar"),
    limit: String(limit),
  });
  return api(`/library/neighbors/${encodeURIComponent(itemId)}?${params}`);
}

export async function getTitleRelations(
  mediaType: string,
  itemId: string | number,
  { idType = "tmdb", relation = "", limit = 50 }: JsonObject = {},
) {
  const params = new URLSearchParams({
    id_type: String(idType || "tmdb"),
    limit: String(limit),
  });
  if (relation) params.set("relation", String(relation));
  return api(
    `/title/${encodeURIComponent(mediaType)}/${encodeURIComponent(itemId)}/relations?${params}`,
  );
}

export async function walkTitleRelations(
  mediaType: string,
  itemId: string | number,
  { idType = "tmdb", relation = "", depth = 1, limit = 50 }: JsonObject = {},
) {
  const params = new URLSearchParams({
    id_type: String(idType || "tmdb"),
    depth: String(depth === 2 ? 2 : 1),
    limit: String(limit),
  });
  if (relation && relation !== "surprising") params.set("relation", String(relation));
  return api(
    `/title/${encodeURIComponent(mediaType)}/${encodeURIComponent(itemId)}/relations/walk?${params}`,
  );
}

export async function queryLibrary(filters: JsonObject = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value == null || value === "") continue;
    if (Array.isArray(value)) {
      const joined = value
        .map((v) => String(v).trim())
        .filter(Boolean)
        .join(",");
      if (joined) params.set(key, joined);
      continue;
    }
    params.set(key, String(value));
  }
  return api(`/library/query?${params}`);
}

/**
 * Search beyond the collection: TMDB titles de-duped against the library,
 * returned as acquisition-capable TitleCard-shaped items. Throws with
 * `error.status === 503` when external search is unavailable (e.g. TMDB not
 * configured) so callers can grey the affordance with a helpful note.
 */
export async function searchExternal({ q, mediaType = "movie", limit = 20 }: JsonObject = {}) {
  const params = new URLSearchParams();
  params.set("q", String(q || "").trim());
  if (mediaType) params.set("media_type", String(mediaType));
  params.set("limit", String(limit));
  return api(`/search/external?${params}`);
}

export async function getLibraryFacets(facetType: string, limit: number = 50, q: string = "") {
  const params = new URLSearchParams({
    facet_type: String(facetType || ""),
    limit: String(limit),
  });
  const query = String(q || "").trim();
  if (query) params.set("q", query);
  return api(`/library/facets?${params}`);
}

export async function getPerson(personRef?: string | number | null) {
  return api(`/person/${encodeURIComponent(String(personRef ?? ""))}`);
}

/** A person's credits that are not in the library. Runs only on Search beyond. */
export async function getPersonBeyond(personRef?: string | number | null) {
  return api(`/person/${encodeURIComponent(String(personRef ?? ""))}/beyond`);
}

export async function resolvePerson(name: string) {
  const params = new URLSearchParams({ name: String(name || "").trim() });
  return api(`/person/resolve?${params}`);
}

export async function getPurgeCandidates() {
  return api("/library/purge-candidates");
}

export async function refreshPurgeCandidates(limit: number = 100) {
  const params = new URLSearchParams({ limit: String(limit) });
  return api(`/library/purge-candidates/refresh?${params}`, {
    method: "POST",
  });
}

/** Owner-only: refresh size/last-watched for visible purge rows. */
export async function enrichPurgeCandidates(ratingKeys: string[]) {
  return api("/library/purge-candidates/enrich", {
    method: "POST",
    body: JSON.stringify({ rating_keys: ratingKeys }),
  });
}

async function readRemovalNdjson(response: Response, onEvent?: (event: JsonObject) => void) {
  const reader = response.body?.getReader?.();
  if (!reader) {
    const payload = await response.json();
    onEvent?.({ type: "complete", result: payload });
    return payload;
  }
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult = null;
  const take = (line: JsParam) => {
    const trimmed = String(line || "").trim();
    if (!trimmed) return;
    const event = JSON.parse(trimmed);
    onEvent?.(event);
    if (event?.type === "complete") finalResult = event.result ?? null;
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let nl = buffer.indexOf("\n");
    while (nl >= 0) {
      take(buffer.slice(0, nl));
      buffer = buffer.slice(nl + 1);
      nl = buffer.indexOf("\n");
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) take(buffer);
  return finalResult;
}

/** Stream per-title removal progress (NDJSON). One library lookup per title. */
async function streamLibraryRemoval(
  path: string,
  ratingKeys: string[],
  {
    mode,
    onEvent,
    signal,
    runId,
  }: {
    mode?: string;
    onEvent?: (event: JsonObject) => void;
    signal?: AbortSignal;
    runId?: string;
  } = {},
) {
  const response = await fetch(`${API}${path}`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", Accept: "application/x-ndjson" },
    body: JSON.stringify({
      rating_keys: ratingKeys,
      mode,
      stream: true,
      run_id: runId,
    }),
    signal,
  });
  if (!response.ok) {
    const text = await response.text();
    throwApiError(text, response.statusText, response.status);
  }
  return readRemovalNdjson(response, onEvent);
}

/** Ask a streamed removal to skip titles that have not started. */
export async function cancelLibraryRemoval(runId: string) {
  return api("/library/items/delete/cancel", {
    method: "POST",
    body: JSON.stringify({ run_id: runId }),
  });
}

/** Owner-only: delete purge candidates. Default ``mode: "full"`` (*arr + Plex + index).
 * Pass ``mode: "index"`` for undoable index-only prune.
 * Pass ``onEvent`` to stream per-title progress.
 */
export async function deletePurgeCandidates(
  ratingKeys: string[],
  {
    mode = "full",
    onEvent,
    signal,
    runId,
  }: {
    mode?: string;
    onEvent?: (event: JsonObject) => void;
    signal?: AbortSignal;
    runId?: string;
  } = {},
) {
  if (onEvent || runId) {
    return streamLibraryRemoval("/library/purge-candidates/delete", ratingKeys, {
      mode,
      onEvent,
      signal,
      runId,
    });
  }
  return api("/library/purge-candidates/delete", {
    method: "POST",
    body: JSON.stringify({ rating_keys: ratingKeys, mode }),
  });
}

/** Owner-only: remove Projectionist library index rows by rating_key.
 * Pass ``mode: "full"`` to also delete via *arr (files + exclusion) and Plex.
 * Pass ``onEvent`` to stream per-title progress instead of one batch response.
 */
export async function deleteLibraryItems(
  ratingKeys: string[],
  {
    mode = "index",
    onEvent,
    signal,
    runId,
  }: {
    mode?: string;
    onEvent?: (event: JsonObject) => void;
    signal?: AbortSignal;
    runId?: string;
  } = {},
) {
  if (onEvent || runId) {
    return streamLibraryRemoval("/library/items/delete", ratingKeys, {
      mode,
      onEvent,
      signal,
      runId,
    });
  }
  return api("/library/items/delete", {
    method: "POST",
    body: JSON.stringify({ rating_keys: ratingKeys, mode }),
  });
}

/** Owner-only: delete bad file(s) in *arr and search for replacements (no exclusion). */
export async function markBadMedia(payload: JsonObject) {
  return api("/library/items/mark-bad-media", {
    method: "POST",
    body: JSON.stringify({ confirm: true, ...(payload || {}) }),
  });
}

/** Mark an in-library title watched/unwatched (updates Projectionist + Plex when configured). */
export async function setLibraryItemWatched(ratingKey: string, watched: boolean = true) {
  return api("/library/items/watched", {
    method: "POST",
    body: JSON.stringify({ rating_key: ratingKey, watched: Boolean(watched) }),
  });
}

export interface LibraryItemsWatchedBulkRequest {
  rating_keys?: string[];
  season_rating_key?: string | null;
  show_rating_key?: string | null;
  show_id?: number | null;
  season_number?: number | null;
  up_to_rating_key?: string | null;
  up_to_season_number?: number | null;
  watched?: boolean;
}

/** Mark episodes, a whole season, a show, or everything up to an episode watched/unwatched in one call. */
export async function setLibraryItemsWatchedBulk(body: LibraryItemsWatchedBulkRequest) {
  const payload: JsonObject = { watched: body.watched !== false };
  if (Array.isArray(body.rating_keys) && body.rating_keys.length > 0) {
    payload.rating_keys = body.rating_keys;
  }
  if (body.season_rating_key) payload.season_rating_key = body.season_rating_key;
  if (body.show_rating_key) payload.show_rating_key = body.show_rating_key;
  if (body.show_id != null) payload.show_id = body.show_id;
  if (body.season_number != null) payload.season_number = body.season_number;
  if (body.up_to_rating_key) payload.up_to_rating_key = body.up_to_rating_key;
  if (body.up_to_season_number != null) payload.up_to_season_number = body.up_to_season_number;
  return api("/library/items/watched/bulk", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function dismissPurgeCandidates(ratingKeys: string[]) {
  return api("/library/purge-candidates/dismiss", {
    method: "POST",
    body: JSON.stringify({ rating_keys: ratingKeys }),
  });
}

export async function getTvProgress() {
  return api("/library/tv/progress");
}

/** Current signed-in user's tracker-backed summary for a movie or episode. */
export async function getWatchSummary(ratingKey: string) {
  return api(`/watch-tracker/summary/${encodeURIComponent(ratingKey)}`);
}

/** Current signed-in user's episode-first rollup for a show. */
export async function getShowWatchSummary(ratingKey: string) {
  return api(`/watch-tracker/shows/${encodeURIComponent(ratingKey)}/summary`);
}

export interface ShowSeasonEpisode {
  id: number | null;
  show_title?: string;
  rating_key: string | null;
  season_number: number | null;
  episode_number: number | null;
  title: string;
  runtime_minutes: number | null;
  view_count: number;
  unwatched: boolean;
  file_size: number;
  aired_at?: string | null;
  air_date?: string | null;
}

export interface ShowSeason {
  season_number: number | null;
  episode_count: number;
  watched_count: number;
  file_size_bytes: number;
  air_date_first?: string | null;
  air_date_last?: string | null;
  episodes: ShowSeasonEpisode[];
}

export interface ShowSeasonsPayload {
  show_id: number | null;
  show_title: string;
  rating_key?: string | null;
  tmdb_id?: number | null;
  tvdb_id?: number | null;
  total_seasons: number;
  total_episodes: number;
  file_size_bytes: number;
  truncated: boolean;
  seasons: ShowSeason[];
}

/** Seasons + nested episodes for a library show (title detail). */
export async function getShowSeasons({
  showId = null,
  tmdbId = null,
  tvdbId = null,
  show = "",
}: JsonObject = {}): Promise<ShowSeasonsPayload> {
  const params = new URLSearchParams();
  if (showId != null && showId !== "") params.set("show_id", String(showId));
  if (tmdbId != null && tmdbId !== "") params.set("tmdb_id", String(tmdbId));
  if (tvdbId != null && tvdbId !== "") params.set("tvdb_id", String(tvdbId));
  if (show) params.set("show", String(show));
  const qs = params.toString();
  return api(`/library/tv/seasons${qs ? `?${qs}` : ""}`);
}

/** Single episode detail (show context + prev/next) for `/title/episode/:ratingKey`. */
export async function getLibraryEpisode(ratingKey: string) {
  const key = String(ratingKey || "").trim();
  if (!key) return Promise.reject(new Error("Missing episode key"));
  return api(`/library/tv/episode/${encodeURIComponent(key)}`);
}

/** Owner season/episode remove via Sonarr episode files + Plex + index. */
export async function removeTvScope(body: JsonObject) {
  return api("/library/tv/remove", {
    method: "POST",
    body: JSON.stringify(body || {}),
  });
}

export async function startLibrarySync() {
  return api("/library/sync", { method: "POST" });
}

export async function getPlexSections() {
  return api("/plex/sections");
}

export async function getCertifications() {
  return api("/setup/certifications");
}

export async function getSettings() {
  return api("/settings");
}

export async function getAskDeleteConfirmation() {
  return api("/settings/ask-delete-confirmation");
}

export async function saveAskDeleteConfirmation(askDeleteConfirmation: boolean | JsonObject) {
  return api("/settings/ask-delete-confirmation", {
    method: "PUT",
    body: JSON.stringify({ ask_delete_confirmation: Boolean(askDeleteConfirmation) }),
  });
}

export async function saveSettings(payload: JsonObject) {
  return api("/settings", {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

/** Owner-only: fetch one stored connection secret for in-place Show. Never log the value. */
export async function revealSettingsSecret(field: string) {
  return api("/settings/secrets/reveal", {
    method: "POST",
    body: JSON.stringify({ field }),
  });
}

export async function rotateMcpKey(which: string) {
  return api("/settings/mcp-keys/rotate", {
    method: "POST",
    body: JSON.stringify({ which }),
  });
}

export async function clearMcpKey(which: string) {
  return api("/settings/mcp-keys/clear", {
    method: "POST",
    body: JSON.stringify({ which }),
  });
}

export async function testService(service: string, settings: JsonObject) {
  const payload = {
    ...settings,
    seerr_url: settings?.seerr?.url ?? settings?.seerr_url ?? "",
    seerr_api_key: settings?.seerr?.api_key ?? settings?.seerr_api_key ?? "",
  };
  return api(`/setup/test/${service}`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

/** Owner-only, step-by-step OpenSubtitles check. Saves nothing; never returns a secret. */
export async function runOpenSubtitlesDiagnostics(settings: JsonObject) {
  return api("/setup/opensubtitles/diagnostics", {
    method: "POST",
    body: JSON.stringify({
      opensubtitles_api_key: settings?.opensubtitles_api_key ?? "",
      opensubtitles_username: settings?.opensubtitles_username ?? "",
      opensubtitles_password: settings?.opensubtitles_password ?? "",
    }),
  });
}

export async function getLiveChannelsStatus({ fresh = false }: { fresh?: boolean } = {}) {
  return api(fresh ? "/admin/live-channels/status?fresh=true" : "/admin/live-channels/status");
}

export async function postLiveChannelsPreflight(body: JsonObject = {}) {
  return api("/admin/live-channels/preflight", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function postLiveChannelsLifecycle(action = "ensure_running") {
  return api("/admin/live-channels/lifecycle", {
    method: "POST",
    body: JSON.stringify({ action }),
  });
}

export async function getLiveChannelsLifecycleStatus() {
  return api("/admin/live-channels/lifecycle-status");
}

export async function getLiveChannelsStarterPack() {
  return api("/admin/live-channels/starter-pack");
}

export async function publishLiveChannelsStarters(body: JsonObject = {}) {
  return api("/admin/live-channels/starters/publish", {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      wire_plex: true,
      fill_programming: true,
      ...body,
    }),
  });
}

export async function getLiveChannelsCraftOptions() {
  return api("/admin/live-channels/craft-options");
}

export async function previewLiveChannelsCraft(body: JsonObject = {}) {
  return api("/admin/live-channels/craft-preview", {
    method: "POST",
    body: JSON.stringify(body || {}),
  });
}

export async function patchLiveChannelsEngineSettings(body: JsonObject = {}) {
  return api("/admin/live-channels/engine-settings", {
    method: "PATCH",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

export async function publishLiveChannelsChannel(body: JsonObject = {}) {
  return api("/admin/live-channels/channels/publish", {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      wire_plex: true,
      fill_programming: true,
      ...body,
    }),
  });
}

export async function publishLiveChannelsFromCollection(body: JsonObject = {}) {
  return api("/admin/live-channels/channels/from-collection", {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

export async function publishLiveChannelsFromShow(body: JsonObject = {}) {
  return api("/admin/live-channels/channels/from-show", {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

export async function publishLiveChannelsFromDescription(body: JsonObject = {}) {
  return api("/admin/live-channels/channels/from-description", {
    method: "POST",
    body: JSON.stringify({
      confirm: false,
      ...body,
    }),
  });
}

export async function getLiveChannelsPublishStatus() {
  return api("/admin/live-channels/publish/status");
}

export async function refillLiveChannelsChannel(channelId: string, body: JsonObject = {}) {
  return api(`/admin/live-channels/channels/${encodeURIComponent(channelId)}/refill`, {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

/** Rebuild every channel with a saved recipe (one job, one after another). */
export async function refillAllLiveChannels(): Promise<{
  ok: boolean;
  rebuilt: number;
  total: number;
  message: string;
  errors: { channel_id: string; error: string }[];
}> {
  return api(`/admin/live-channels/refill-all`, {
    method: "POST",
    body: JSON.stringify({ confirm: true }),
  });
}

export async function patchLiveChannelsStationSettings(channelId: string, body: JsonObject = {}) {
  return api(`/admin/live-channels/channels/${encodeURIComponent(channelId)}/settings`, {
    method: "PATCH",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

export async function getLiveChannelSubtitles(channelId: string) {
  return api(`/live-channels/channels/${encodeURIComponent(channelId)}/subtitles`);
}

export async function downloadLiveChannelSubtitles(channelId: string, body: JsonObject = {}) {
  return api(`/live-channels/channels/${encodeURIComponent(channelId)}/subtitles/download`, {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

export async function getLibraryItemSubtitles(
  ratingKey: string,
): Promise<import("./types").LibrarySubtitlesResponse> {
  return api(`/library/items/${encodeURIComponent(ratingKey)}/subtitles`);
}

export async function downloadLibraryItemSubtitles(
  ratingKey: string,
  body: JsonObject = {},
): Promise<import("./types").LibrarySubtitlesResponse> {
  return api(`/library/items/${encodeURIComponent(ratingKey)}/subtitles/download`, {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      ...body,
    }),
  });
}

export async function postLiveChannelsContinuityRepair(body: JsonObject = {}) {
  return api("/admin/live-channels/continuity/repair", {
    method: "POST",
    body: JSON.stringify({
      confirm: true,
      rescan: true,
      repair: true,
      refill_lineups: true,
      ...body,
    }),
  });
}

export async function getLiveChannelsContinuityStatus() {
  return api("/admin/live-channels/continuity/status");
}

export async function deleteLiveChannelsChannel(channelId: string) {
  return api(`/admin/live-channels/channels/${encodeURIComponent(channelId)}`, {
    method: "DELETE",
  });
}

export async function getLiveChannelsPlexAttach() {
  return api("/admin/live-channels/plex-attach");
}

export async function postLiveChannelsPlexAttachGuide() {
  return api("/admin/live-channels/plex-attach-guide", { method: "POST", body: "{}" });
}

export async function postLiveChannelsPlexRepair() {
  return api("/admin/live-channels/plex-repair", { method: "POST", body: "{}" });
}

export async function getLiveChannelsTunarrLogs(lines: number = 200) {
  const limit = Math.max(1, Math.min(Number(lines) || 200, 2000));
  return api(`/admin/live-channels/tunarr-logs?lines=${limit}`);
}

export async function listRequests(params: QueryParams = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return api(`/requests${query ? `?${query}` : ""}`);
}

export async function proposeAction(body: JsonObject) {
  return api("/actions/propose", {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export async function confirmAction(token: string, confirmed = true) {
  return api("/actions/confirm", {
    method: "POST",
    body: JSON.stringify({ token, confirmed }),
  });
}

export async function listScheduledTasks() {
  return api("/admin/scheduled-tasks");
}

/** Owner: Admin → Health stat cards and Recent problems. */
export async function getAdminHealthSummary() {
  return api("/admin/health/summary");
}

export type TmdbData = {
  needs_owner: boolean;
  since: number | null;
  oldest: number | null;
  kinds: { id: string; label: string; count: number }[];
};

export async function getTmdbData() {
  return api<TmdbData>("/admin/tmdb-data");
}

export async function deleteTmdbData() {
  return api<{ needs_owner: boolean; started: boolean }>("/admin/tmdb-data/delete", {
    method: "POST",
    body: JSON.stringify({ confirm: true }),
  });
}

export type OffsiteBackup = {
  enabled: boolean;
  dir: string;
  keep: number;
  state: {
    last_ok_at?: number | null;
    last_ok_file?: string;
    last_ok_size?: number;
    last_error?: string;
    last_error_at?: number | null;
    last_attempt_at?: number | null;
  };
};

export type OffsiteCheck = {
  dir: string;
  ok: boolean;
  problems: string[];
  free_bytes: number | null;
  need_bytes: number | null;
};

export async function getOffsiteBackup() {
  return api<OffsiteBackup>("/admin/backup/offsite");
}

export async function saveOffsiteBackup(body: { enabled: boolean; dir: string; keep: number }) {
  return api<OffsiteBackup>("/admin/backup/offsite", { method: "PUT", body: JSON.stringify(body) });
}

export async function checkOffsiteBackup(dir: string) {
  return api<OffsiteCheck>("/admin/backup/offsite/check", {
    method: "POST",
    body: JSON.stringify({ dir }),
  });
}

export async function copyOffsiteBackupNow() {
  return api<OffsiteBackup>("/admin/backup/offsite/copy", { method: "POST" });
}

export type OwnerAlertKind = "backup" | "secrets" | "people" | "recovery";

export type OwnerAlerts = {
  kinds: { id: OwnerAlertKind; label: string; enabled: boolean; last_sent_at?: number | null }[];
  email_ready: boolean;
  apprise_ready: boolean;
};

export async function getOwnerAlerts() {
  return api<OwnerAlerts>("/admin/owner-alerts");
}

export async function saveOwnerAlerts(body: Partial<Record<OwnerAlertKind, boolean>>) {
  return api<OwnerAlerts>("/admin/owner-alerts", { method: "PUT", body: JSON.stringify(body) });
}

export type PlexWebhookStatus = {
  plex_connected: boolean;
  plex_pass_webhooks: boolean | null;
  registered: boolean;
  registered_origin: string;
  suggested_base_url: string;
  has_secret: boolean;
  last_seen_at: number | null;
  registered_at: number | null;
  error?: string;
};

/** Owner: inspect Plex webhook registration status and suggested LAN address. */
export async function getPlexWebhookStatus(): Promise<PlexWebhookStatus> {
  return (await api("/admin/plex-webhook/status")) as unknown as PlexWebhookStatus;
}

/** Owner: register or update the Projectionist webhook on the owner's Plex account. */
export async function registerPlexWebhook(baseUrl?: string): Promise<PlexWebhookStatus> {
  const payload: JsonObject = {};
  if (typeof baseUrl === "string" && baseUrl.trim()) {
    payload.base_url = baseUrl.trim();
  }
  return (await api("/admin/plex-webhook/register", {
    method: "POST",
    body: JSON.stringify(payload),
  })) as unknown as PlexWebhookStatus;
}

/** Owner: remove only Projectionist's webhook from the owner's Plex account. */
export async function deletePlexWebhook(): Promise<PlexWebhookStatus> {
  return (await api("/admin/plex-webhook", {
    method: "DELETE",
  })) as unknown as PlexWebhookStatus;
}

/** Owner: Overview rollup — stewardship + Monday checklists, secrets card, needs attention. */
export async function getOwnerOpsOverview() {
  return api("/admin/ops/overview");
}

/** Owner: hide a Home Needs you row until that cause gets worse. */
export async function dismissAdminAttention(key: string) {
  return api(`/admin/attention/${encodeURIComponent(key)}/dismiss`, { method: "POST" });
}

/** Owner: hours watched from the watch ledger. */
export async function getAdminWatchHours(days = 14) {
  return api(`/admin/watch-hours?days=${encodeURIComponent(String(days))}`);
}

/** Owner: decline every pending join request. */
export async function denyAllAccessRequests() {
  return api("/admin/access-requests/deny-all", { method: "POST" });
}

/** Owner: Household pulse — weekly on-box totals, north-star and guardrails. */
export async function getHouseholdPulse() {
  return api("/admin/pulse");
}

/** Owner: hide the Home "Finish setting up" card until an open item changes. */
export async function hideFinishSetup(fingerprint: string) {
  return api("/admin/finish-setup/hide", {
    method: "POST",
    body: JSON.stringify({ fingerprint }),
  });
}

/** Owner: mark the remote-access guide as read for Finish setting up. */
export async function markFinishSetupRemoteRead() {
  return api("/admin/finish-setup/remote-read", { method: "POST" });
}

/** Owner: skip/restore a setup row, or review/reopen a Monday pass step. */
export async function setOwnerChecklistMark(scope: string, itemId: string, status: string) {
  return api(`/admin/ops/checklist/${encodeURIComponent(scope)}/${encodeURIComponent(itemId)}`, {
    method: "PUT",
    body: JSON.stringify({ status }),
  });
}

/** Owner: queue Warm Explore tasks one after another and tick the catch-up step. */
export async function runMondayCatchUp() {
  return api("/admin/ops/monday-pass/catch-up", { method: "POST" });
}

export async function completeMondayPass() {
  return api("/admin/ops/monday-pass/complete", { method: "POST" });
}

/** Owner: security audit trail (sign-ins, passwords, invites, roles, settings). */
export async function getSecurityAudit({
  event = "",
  userId = "",
  limit = 50,
  offset = 0,
}: JsonObject = {}) {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (event) params.set("event", String(event));
  if (userId) params.set("user_id", String(userId));
  return api(`/admin/security-audit?${params}`);
}

export async function optimizeScheduledTaskRates({ dry_run = false }: JsonObject = {}) {
  const search = new URLSearchParams();
  if (dry_run) search.set("dry_run", "true");
  const query = search.toString() ? `?${search}` : "";
  return api(`/admin/scheduled-tasks/optimize-rates${query}`, {
    method: "POST",
  });
}

export async function runScheduledTask(name: string, { wait = false }: JsonObject = {}) {
  const query = wait ? "?wait=true" : "";
  return api(`/admin/scheduled-tasks/${encodeURIComponent(name)}/run${query}`, {
    method: "POST",
  });
}

export async function getSubtitleBackfill() {
  return api(`/admin/subtitles/backfill`);
}

export async function startSubtitleBackfill() {
  return api(`/admin/subtitles/backfill`, { method: "POST" });
}

export async function stopSubtitleBackfill() {
  return api(`/admin/subtitles/backfill/stop`, { method: "POST" });
}

export async function updateScheduledTask(name: string, payload: JsonObject) {
  return api(`/admin/scheduled-tasks/${encodeURIComponent(name)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function resetScheduledTaskQuarantine(name: string) {
  return api(`/admin/scheduled-tasks/${encodeURIComponent(name)}/reset`, {
    method: "POST",
  });
}

export async function getScheduledTaskLog(
  name: string,
  { after_seq = 0, limit = 200 }: JsonObject = {},
) {
  const search = new URLSearchParams({
    after_seq: String(after_seq || 0),
    limit: String(limit || 200),
  });
  return api(`/admin/scheduled-tasks/${encodeURIComponent(name)}/log?${search}`);
}

export async function getScheduledTaskHistory(name: string, { limit = 50 }: JsonObject = {}) {
  const search = new URLSearchParams({ limit: String(limit || 50) });
  return api(`/admin/scheduled-tasks/${encodeURIComponent(name)}/history?${search}`);
}

export async function getAllScheduledTaskHistory({ limit = 100 }: JsonObject = {}) {
  const search = new URLSearchParams({ limit: String(limit || 100) });
  return api(`/admin/scheduled-tasks-history?${search}`);
}

export async function getScheduledTaskRate(name: string, { lookback_hours = 72 }: JsonObject = {}) {
  const search = new URLSearchParams({
    lookback_hours: String(lookback_hours || 72),
  });
  return api(`/admin/scheduled-tasks/${encodeURIComponent(name)}/rate?${search}`);
}

export async function getLlmUsage({ days = 7, model, purpose, persona_id }: JsonObject = {}) {
  const search = new URLSearchParams({ days: String(days || 7) });
  if (model) search.set("model", model);
  if (purpose) search.set("purpose", purpose);
  if (persona_id) search.set("persona_id", persona_id);
  return api(`/admin/llm/usage?${search}`);
}

export async function getLlmModelCatalog() {
  return api("/admin/llm/models");
}

export async function listHolidays() {
  return api("/admin/holidays");
}

export async function createHoliday(payload: JsonObject) {
  return api("/admin/holidays", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateHoliday(observanceId: string | number, payload: JsonObject) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function deleteHoliday(observanceId: string) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}`, {
    method: "DELETE",
  });
}

export async function restoreHolidayDefaults() {
  return api("/admin/holidays/restore-defaults", { method: "POST" });
}

export async function getHolidayRail(observanceId: string | number) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}/rail`);
}

export async function setHolidayRailTitle(observanceId: string | number, payload: JsonObject) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}/rail/titles`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export async function clearHolidayRailTitle(observanceId: string, libraryItemId: string) {
  return api(
    `/admin/holidays/${encodeURIComponent(observanceId)}/rail/titles/${encodeURIComponent(libraryItemId)}`,
    { method: "DELETE" },
  );
}

export async function searchHolidayLibrary(q: string, { limit = 12 }: JsonObject = {}) {
  const search = new URLSearchParams({ q: q || "", limit: String(limit || 12) });
  return api(`/admin/holidays-library-search?${search}`);
}

export async function refreshHolidaySchedule() {
  return api("/admin/holidays-schedule/refresh", { method: "POST" });
}

/** Owner: order a seasonal shelf — pins these titles to the front, in this order. */
export async function setHolidayRailOrder(
  observanceId: string | number,
  libraryItemIds: (string | number)[],
) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}/rail/order`, {
    method: "PUT",
    body: JSON.stringify({ library_item_ids: libraryItemIds }),
  });
}

/** Owner: ask the professor to propose seasonal shelf picks + staff-pick notes. */
export async function proposeHolidayRailCuration(
  observanceId: string | number,
  { limit = 10, role_mix = null }: JsonObject = {},
) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}/rail/curate`, {
    method: "POST",
    body: JSON.stringify({ limit, ...(role_mix ? { role_mix } : {}) }),
  });
}

/** Owner: confirm a professor proposal (replaces shelf order, notes, and theme). */
export async function applyHolidayRailCuration(
  observanceId: string | number,
  picks: JsonObject[],
  { theme = null }: { theme?: string | null } = {},
) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}/rail/curate/apply`, {
    method: "POST",
    body: JSON.stringify({ picks, ...(theme ? { theme } : {}) }),
  });
}

/** Owner: save the role balance the next curator pass should follow. */
export async function setHolidayRailMix(observanceId: string | number, roleMix: JsonObject) {
  return api(`/admin/holidays/${encodeURIComponent(observanceId)}/rail/mix`, {
    method: "PUT",
    body: JSON.stringify({ role_mix: roleMix }),
  });
}

/** Owner: save a staff-pick curator note for one shelf title. */
export async function setHolidayRailCuratorNote(
  observanceId: string | number,
  libraryItemId: string | number,
  curatorNote: string,
) {
  return api(
    `/admin/holidays/${encodeURIComponent(observanceId)}/rail/titles/${encodeURIComponent(libraryItemId)}/note`,
    {
      method: "PATCH",
      body: JSON.stringify({ curator_note: curatorNote ?? "" }),
    },
  );
}

/** Owner: weekly household letter — toggles + this week's text. */
export async function getWeeklyLetter() {
  return api("/admin/weekly-letter");
}

export async function saveWeeklyLetterSettings(payload: JsonObject) {
  return api("/admin/weekly-letter", {
    method: "PUT",
    body: JSON.stringify(payload || {}),
  });
}

export async function sendWeeklyLetterNow() {
  return api("/admin/weekly-letter/send", { method: "POST" });
}

export async function listPairedDevices() {
  return api<{ devices?: JsonObject[] }>("/devices");
}

export async function claimAppleTv(code: string, ownerCode?: string) {
  return api("/devices/pair/claim", {
    method: "POST",
    body: JSON.stringify({ code, owner_code: ownerCode }),
  });
}

export async function revokeAppleTv(deviceId: string) {
  return api(`/devices/${encodeURIComponent(deviceId)}/revoke`, { method: "POST" });
}

export async function throwToAppleTv(deviceId: string, payload: JsonObject) {
  return api(`/devices/${encodeURIComponent(deviceId)}/throw`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function listSendTargets(ratingKey = "") {
  const key = String(ratingKey || "").trim();
  const query = key ? `?rating_key=${encodeURIComponent(key)}` : "";
  return api<{ targets?: JsonObject[] }>(`/devices/send-targets${query}`);
}

export async function openBrowserTab(label = "This browser") {
  return api<{ id?: string; kind?: string; label?: string }>("/screens/tabs", {
    method: "POST",
    body: JSON.stringify({ label }),
  });
}

export async function heartbeatBrowserTab(tabId: string) {
  return api(`/screens/tabs/${encodeURIComponent(tabId)}/heartbeat`, { method: "POST" });
}

export async function closeBrowserTab(tabId: string) {
  return api(`/screens/tabs/${encodeURIComponent(tabId)}`, { method: "DELETE" });
}

export async function listQueuedSends(sessionId: string) {
  return api<{ sends?: JsonObject[] }>(
    `/sessions/${encodeURIComponent(sessionId)}/queued-sends`,
  );
}

export async function decideQueuedSend(
  sessionId: string,
  payload: { decision: string; send_id?: string },
) {
  return api(`/sessions/${encodeURIComponent(sessionId)}/queued-sends`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export type RoomStatus = "playing" | "paused" | "idle" | "offline";

export type RoomNowPlaying = {
  title: string;
  rating_key: string;
  media_type?: string;
  year?: number | null;
  subtitle?: string | null;
  show_title?: string | null;
  season_number?: number | null;
  episode_number?: number | null;
  episode_title?: string | null;
  poster_url?: string | null;
  position_ms: number;
  duration_ms: number;
  server_time_ms?: number;
  state?: string;
  subtitles_on?: boolean;
  volume?: number;
  muted?: boolean;
};

export type RoomInfo = {
  id: string;
  name: string;
  kind: string;
  status: RoomStatus;
  session_id?: string | null;
  started_by?: string | null;
  can_control?: boolean;
  now_playing?: RoomNowPlaying | null;
};

export type RoomCommandName =
  | "play"
  | "pause"
  | "toggle"
  | "seek"
  | "seek_delta"
  | "seek-10"
  | "seek+10"
  | "skip"
  | "up"
  | "down"
  | "left"
  | "right"
  | "ok"
  | "back"
  | "subtitles"
  | "volume_up"
  | "volume_down"
  | "mute"
  | "volume"
  | "next"
  | "stop";

export type RoomCommandPayload = {
  command: RoomCommandName;
  ms?: number;
  position_ms?: number;
  delta_ms?: number;
  seconds?: number;
  s?: number;
  level?: number;
  value?: number;
  muted?: boolean;
  enabled?: boolean;
  id?: string;
};

export type RoomCommandResponse = {
  ok: boolean;
  room_id?: string;
  session_id?: string | null;
  command?: string;
  status?: RoomStatus;
  state?: string;
  position_ms?: number;
  server_time_ms?: number;
  subtitles_on?: boolean;
  volume?: number;
  muted?: boolean;
  now_playing?: RoomNowPlaying | null;
  detail?: string;
  code?: string;
};

export async function listRooms() {
  return api<{ rooms?: RoomInfo[] }>("/rooms");
}

export async function postRoomCommand(roomId: string, payload: RoomCommandPayload) {
  return api<RoomCommandResponse>(`/rooms/${encodeURIComponent(roomId)}/command`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function renameRoom(roomId: string, name: string) {
  return api(`/rooms/${encodeURIComponent(roomId)}`, {
    method: "PATCH",
    body: JSON.stringify({ name }),
  });
}

export async function openSharedSession(payload: JsonObject) {
  return api<JsonObject>("/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function readSharedSession(sessionId: string) {
  return api<JsonObject>(`/sessions/${encodeURIComponent(sessionId)}`);
}

export async function joinRoom(roomId: string, code = "") {
  return api<JsonObject>(`/rooms/${encodeURIComponent(roomId)}/join`, {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function postSessionCommand(sessionId: string, payload: JsonObject) {
  return api<JsonObject>(`/sessions/${encodeURIComponent(sessionId)}/commands`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function patchSharedSession(sessionId: string, payload: JsonObject) {
  return api<JsonObject>(`/sessions/${encodeURIComponent(sessionId)}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export async function readJoinCode(sessionId: string) {
  return api<{ code?: string }>(`/sessions/${encodeURIComponent(sessionId)}/code`);
}

export async function readSessionCaptions(sessionId: string, language = "en") {
  const lang = encodeURIComponent(String(language || "en").trim() || "en");
  return api<{ language?: string; cues?: JsonObject[] }>(
    `/sessions/${encodeURIComponent(sessionId)}/captions?language=${lang}`,
  );
}

export async function listJoinRequests(sessionId: string) {
  return api<{ requests?: JsonObject[] }>(
    `/sessions/${encodeURIComponent(sessionId)}/join-requests`,
  );
}

export async function decideJoinRequest(
  sessionId: string,
  requestId: string,
  decision: "approve" | "not_now",
) {
  return api(
    `/sessions/${encodeURIComponent(sessionId)}/join-requests/${encodeURIComponent(requestId)}`,
    {
      method: "POST",
      body: JSON.stringify({ decision }),
    },
  );
}

export async function markPickOpened(rec: string, ratingKey: string) {
  return api("/curator/picks/opened", {
    method: "POST",
    body: JSON.stringify({ rec, rating_key: ratingKey }),
  });
}

export async function askYouthTitle(ratingKey: string) {
  return api("/youth/asks", {
    method: "POST",
    body: JSON.stringify({ rating_key: ratingKey }),
  });
}

export async function listYouthAsks() {
  return api<{ asks?: JsonObject[] }>("/youth/asks");
}

export async function answerYouthAsk(
  approvalId: string,
  decision: "allow_once" | "not_this_one" | "later",
) {
  return api(`/youth/asks/${encodeURIComponent(approvalId)}`, {
    method: "POST",
    body: JSON.stringify({ decision }),
  });
}

export async function listYouthGrants() {
  return api<{ grants?: JsonObject[] }>("/youth/grants");
}

export async function revokeYouthGrant(grantId: string) {
  return api(`/youth/grants/${encodeURIComponent(grantId)}`, { method: "DELETE" });
}

export async function getMyRequestRules() {
  return api<{
    owner?: boolean;
    limit?: number;
    used?: number;
    remaining?: number | null;
    remaining_copy?: string;
    owner_name?: string;
    held?: Array<{ id?: string; title?: string; waiting_for?: string }>;
  }>("/me/request-rules");
}

export async function listHeldRequests() {
  return api<{ held?: JsonObject[]; count?: number }>("/requests/held");
}

export async function answerHeldRequest(heldId: string, decision: "send" | "decline") {
  return api(`/requests/held/${encodeURIComponent(heldId)}`, {
    method: "POST",
    body: JSON.stringify({ decision }),
  });
}

export async function listSessionApprovals() {
  return api<{ approvals?: JsonObject[] }>("/session-approvals");
}

export async function decideSessionApproval(approvalId: string, decision: "approve" | "not_now") {
  return api(`/session-approvals/${encodeURIComponent(approvalId)}`, {
    method: "POST",
    body: JSON.stringify({ decision }),
  });
}

export { getExploreTag } from "./exploreTags";
export async function getMyTitlePrefs(ratingKey: string) {
  return api<{ audio_track?: string | null; subtitle_delay_s?: number | null }>(
    `/me/title-prefs/${encodeURIComponent(ratingKey)}`,
  );
}

export async function putMyTitlePrefs(
  ratingKey: string,
  payload: { audio_track?: string | null; subtitle_delay_s?: number | null },
) {
  return api(`/me/title-prefs/${encodeURIComponent(ratingKey)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export type {
  ExploreTagCounts,
  ExploreTagItem,
  ExploreTagKind,
  ExploreTagMediaType,
  ExploreTagNearby,
  ExploreTagParams,
  ExploreTagResponse,
  ExploreTagSort,
} from "./exploreTags";
