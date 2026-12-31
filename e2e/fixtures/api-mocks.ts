import type { Page, Route } from "@playwright/test";

const MOCK_SECTIONS = [
  { key: "1", title: "Movies", type: "movie" },
  { key: "2", title: "TV Shows", type: "show" },
];

const certifiedServices = new Set<string>();
let forceWizardIncomplete = false;
/** Overlay for GET /api/settings. A successful mocked test persists like the server. */
let mockSettingsOverlay: Record<string, unknown> = {};

type MockThread = {
  id: string;
  thread_title: string;
  context_hash: string;
  lens_id: string;
  created_at: number;
  updated_at: number;
  message_count: number;
  preview: string;
};

type MockMessage = {
  id: string;
  role: string;
  blocks: Array<{ type: string; content: string }>;
  created_at: number;
  lens_id: string;
};

const mockThreads = new Map<string, MockThread>();
const mockMessages = new Map<string, MockMessage[]>();
const mockFeedback = new Map<string, Map<string, "helpful" | "not_helpful">>();

function nowSeconds() {
  return Math.floor(Date.now() / 1000);
}

/** Chat stream moved from GET query params to POST JSON (native EventSource cannot POST). */
function chatStreamRequestParts(request: { method: () => string; url: () => string; postDataJSON: () => unknown }) {
  const method = request.method();
  if (method === "POST") {
    let message = "hello";
    let sessionId = "";
    try {
      const body = request.postDataJSON() as { message?: string; session_id?: string };
      message = body.message || message;
      sessionId = body.session_id || "";
    } catch {
      // ignore malformed bodies in tests
    }
    return {
      message,
      sessionId: sessionId || crypto.randomUUID().replace(/-/g, ""),
    };
  }
  const url = new URL(request.url());
  return {
    message: url.searchParams.get("message") || "hello",
    sessionId: url.searchParams.get("session_id") || crypto.randomUUID().replace(/-/g, ""),
  };
}

function isChatStreamMethod(method: string) {
  return method === "POST" || method === "GET";
}

const MOCK_RECENTLY_ADDED_ITEM = {
  id: 1,
  title: "Alien",
  year: 1979,
  media_type: "movie",
  tmdb_id: 348,
  rating_key: "plex-348",
  poster_url: "",
  added_at: Math.floor(Date.now() / 1000) - 86400,
};

const MOCK_ON_THIS_DAY_ITEM = {
  id: 2,
  title: "Jaws",
  year: 1975,
  media_type: "movie",
  tmdb_id: 578,
  poster_url: "",
  anniversary_context: "Released 50 years ago",
};

const MOCK_EXPLORE_OVERVIEW = {
  total: 5000,
  movies: 4200,
  shows: 800,
  decades: [{ decade: "1970s", decade_start: 1970, count: 142 }],
  top_genres: [{ genre: "Drama", count: 1868 }],
};

const MOCK_EXPLORE_HEALTH = {
  total: 5000,
  unwatched_pct: 41.2,
  stale_adds: 88,
  rating_coverage_pct: 22.5,
};

function emptyExploreRail(feed: string, note: string | null = null) {
  return { feed, total: 0, note, items: [] as unknown[] };
}

/** Single Explore home payload (`GET /api/library/feeds/hub`). */
export function mockExploreHubPayload(overrides: Record<string, unknown> = {}) {
  const railsOverride = (overrides.rails || {}) as Record<string, unknown>;
  return {
    feed: "explore-hub",
    generated_at: nowSeconds(),
    cached: false,
    rails: {
      continue_watching: emptyExploreRail("continue-watching"),
      unfinished: emptyExploreRail("unfinished"),
      afterglow: emptyExploreRail("afterglow"),
      recently_added: {
        feed: "recently-added",
        days: 30,
        total: 1,
        note: null,
        items: [MOCK_RECENTLY_ADDED_ITEM],
      },
      recently_added_episodes: emptyExploreRail("recently-added-episodes"),
      recent_releases: {
        feed: "recent-releases",
        days: 90,
        total: 0,
        note: "No library titles released in the last 90 days.",
        items: [],
      },
      revisit_these: emptyExploreRail("revisit-these"),
      on_this_day: {
        feed: "on-this-day",
        mode: "milestone_fallback",
        total: 1,
        note: "Showing milestone-year fallback.",
        items: [MOCK_ON_THIS_DAY_ITEM],
      },
      director_spotlight: emptyExploreRail("director-spotlight"),
      genre_spotlight: emptyExploreRail("genre-spotlight"),
      seasonal_spotlight: emptyExploreRail("seasonal-spotlight"),
      ...railsOverride,
    },
    overview: (overrides.overview as Record<string, unknown>) || MOCK_EXPLORE_OVERVIEW,
    health: (overrides.health as Record<string, unknown>) || MOCK_EXPLORE_HEALTH,
    ...Object.fromEntries(Object.entries(overrides).filter(([key]) => key !== "rails" && key !== "overview" && key !== "health")),
  };
}

function ensureMockThread(sessionId: string, title = "New conversation") {
  if (!mockThreads.has(sessionId)) {
    const now = nowSeconds();
    mockThreads.set(sessionId, {
      id: sessionId,
      thread_title: title,
      context_hash: "general",
      lens_id: "general",
      created_at: now,
      updated_at: now,
      message_count: 0,
      preview: "",
    });
    mockMessages.set(sessionId, []);
  }
  return mockThreads.get(sessionId)!;
}

/** Per signed-in member, matching `/api/me/title-prefs` and `PATCH /api/auth/me` playback. */
type MockTitlePrefs = { rating_key: string; audio_track: string | null; subtitle_delay_s: number };
const mockTitlePrefs = new Map<string, Map<string, MockTitlePrefs>>();
const mockPlaybackByUser = new Map<string, Record<string, unknown>>();
let mockAccountUserId = "local";

export function setMockAccountUser(userId: string) {
  mockAccountUserId = String(userId || "local").trim() || "local";
}

export function seedMockTitlePrefs(
  userId: string,
  ratingKey: string,
  prefs: { audio_track?: string | null; subtitle_delay_s?: number | null },
) {
  putMockTitlePrefs(userId, ratingKey, prefs);
}

function emptyMockTitlePrefs(ratingKey: string): MockTitlePrefs {
  return { rating_key: ratingKey, audio_track: null, subtitle_delay_s: 0 };
}

function getMockTitlePrefs(userId: string, ratingKey: string): MockTitlePrefs {
  return mockTitlePrefs.get(userId)?.get(ratingKey) || emptyMockTitlePrefs(ratingKey);
}

function putMockTitlePrefs(
  userId: string,
  ratingKey: string,
  patch: { audio_track?: string | null; subtitle_delay_s?: number | null },
): MockTitlePrefs {
  const current = getMockTitlePrefs(userId, ratingKey);
  const next: MockTitlePrefs = {
    rating_key: ratingKey,
    audio_track:
      patch.audio_track === undefined
        ? current.audio_track
        : String(patch.audio_track || "").trim() || null,
    subtitle_delay_s:
      patch.subtitle_delay_s === undefined || patch.subtitle_delay_s === null
        ? current.subtitle_delay_s
        : Math.round(Number(patch.subtitle_delay_s) * 10) / 10,
  };
  let byKey = mockTitlePrefs.get(userId);
  if (!byKey) {
    byKey = new Map();
    mockTitlePrefs.set(userId, byKey);
  }
  if (!next.audio_track && next.subtitle_delay_s === 0) byKey.delete(ratingKey);
  else byKey.set(ratingKey, next);
  return getMockTitlePrefs(userId, ratingKey);
}

export function resetMockAccount() {
  mockTitlePrefs.clear();
  mockPlaybackByUser.clear();
  mockAccountUserId = "local";
}

export function resetMockCertifications() {
  certifiedServices.clear();
  forceWizardIncomplete = false;
  mockSettingsOverlay = {};
  mockThreads.clear();
  mockMessages.clear();
  mockFeedback.clear();
  resetMockAccount();
}

/** GET and PATCH `/api/auth/me`, keeping playback on the signed-in member. */
export async function mockAuthMe(page: Page, user: Record<string, unknown>) {
  const userId = String(user.id || "local");
  setMockAccountUser(userId);
  await page.route("**/api/auth/me", async (route: Route) => {
    const method = route.request().method();
    if (method === "PATCH") {
      const body = (route.request().postDataJSON() || {}) as Record<string, unknown>;
      const playback = body.playback;
      if (playback && typeof playback === "object") {
        mockPlaybackByUser.set(userId, {
          ...(mockPlaybackByUser.get(userId) || {}),
          ...(playback as Record<string, unknown>),
        });
      }
      for (const [key, value] of Object.entries(body)) {
        if (key !== "playback") user[key] = value;
      }
    }
    const playback = mockPlaybackByUser.get(userId);
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user: playback ? { ...user, playback } : { ...user },
      }),
    });
  });
}

function nonEmptyString(value: unknown): string {
  const text = typeof value === "string" ? value.trim() : "";
  return text;
}

/**
 * Mirror `persist_tested_fields` + public `*_key_set` flags after a successful
 * `/api/setup/test/<service>`. A failed test must not call this.
 */
function persistMockedServiceTest(service: string, body: Record<string, unknown>) {
  if (service === "llm") {
    const provider = nonEmptyString(body.llm_provider);
    const baseUrl = nonEmptyString(body.llm_base_url);
    const model = nonEmptyString(body.llm_model);
    const key = nonEmptyString(body.llm_api_key);
    if (provider) mockSettingsOverlay.llm_provider = provider;
    if (baseUrl) mockSettingsOverlay.llm_base_url = baseUrl;
    if (model) mockSettingsOverlay.llm_model = model;
    if (key) mockSettingsOverlay.llm_api_key_set = true;
    return;
  }
  if (service === "plex") {
    const url = nonEmptyString(body.plex_url);
    const token = nonEmptyString(body.plex_token);
    if (url) mockSettingsOverlay.plex_url = url;
    if (token) mockSettingsOverlay.plex_token_set = true;
    return;
  }
  if (service === "radarr") {
    const url = nonEmptyString(body.radarr_url);
    const key = nonEmptyString(body.radarr_api_key);
    if (url) mockSettingsOverlay.radarr_url = url;
    if (key) mockSettingsOverlay.radarr_api_key_set = true;
    return;
  }
  if (service === "sonarr") {
    const url = nonEmptyString(body.sonarr_url);
    const key = nonEmptyString(body.sonarr_api_key);
    if (url) mockSettingsOverlay.sonarr_url = url;
    if (key) mockSettingsOverlay.sonarr_api_key_set = true;
    return;
  }
  if (service === "tmdb") {
    if (nonEmptyString(body.tmdb_api_key)) mockSettingsOverlay.tmdb_api_key_set = true;
    return;
  }
  if (service === "fanart") {
    if (nonEmptyString(body.fanart_api_key)) mockSettingsOverlay.fanart_api_key_set = true;
    return;
  }
  if (service === "opensubtitles") {
    if (nonEmptyString(body.opensubtitles_api_key)) mockSettingsOverlay.opensubtitles_api_key_set = true;
    const osUser = nonEmptyString(body.opensubtitles_username);
    if (osUser) mockSettingsOverlay.opensubtitles_username = osUser;
    if (nonEmptyString(body.opensubtitles_password)) mockSettingsOverlay.opensubtitles_password_set = true;
    return;
  }
  if (service === "tautulli") {
    const url = nonEmptyString(body.tautulli_url);
    const key = nonEmptyString(body.tautulli_api_key);
    if (url) mockSettingsOverlay.tautulli_url = url;
    if (key) mockSettingsOverlay.tautulli_api_key_set = true;
    return;
  }
  if (service === "seerr") {
    const url = nonEmptyString(body.seerr_url);
    const key = nonEmptyString(body.seerr_api_key);
    const previous =
      mockSettingsOverlay.seerr && typeof mockSettingsOverlay.seerr === "object"
        ? { ...(mockSettingsOverlay.seerr as Record<string, unknown>) }
        : {};
    if (url) previous.url = url;
    if (key) previous.api_key_set = true;
    mockSettingsOverlay.seerr = previous;
  }
}

function mergeSettingsWithMockOverlay(body: Record<string, unknown>) {
  const merged: Record<string, unknown> = { ...body, ...mockSettingsOverlay };
  if (mockSettingsOverlay.seerr && typeof body.seerr === "object" && body.seerr) {
    merged.seerr = {
      ...(body.seerr as Record<string, unknown>),
      ...(mockSettingsOverlay.seerr as Record<string, unknown>),
    };
  }
  // Secrets stay masked on GET, same as the real settings payload.
  merged.llm_api_key = "";
  merged.plex_token = "";
  merged.radarr_api_key = "";
  merged.sonarr_api_key = "";
  merged.tmdb_api_key = "";
  merged.fanart_api_key = "";
  merged.opensubtitles_api_key = "";
  merged.opensubtitles_password = "";
  merged.tautulli_api_key = "";
  merged.omdb_api_key = "";
  merged.tvdb_api_key = "";
  return merged;
}

/** Keep Config in the onboarding wizard even when the shared e2e server already completed setup. */
export function setForceWizardIncomplete(value = true) {
  forceWizardIncomplete = value;
}

function certificationEntry(certified: boolean) {
  return {
    certified,
    connection_status: certified ? "verified" : "unverified",
    last_tested_at: certified ? new Date().toISOString() : null,
  };
}

export async function mockCuratorApis(page: Page) {
  if (process.env.E2E_MOCK_APIS === "0") {
    return;
  }

  await page.route("**/api/me/profile", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        year: 2026,
        films: 0,
        episodes: 0,
        hours: 0,
        top_genre: null,
        longest_streak_days: 0,
        recent_titles: [],
        badges: 0,
        curator_note: "",
        member_since: 1_700_000_000,
        youth_limit: null,
      }),
    });
  });
  await page.route("**/api/me/sign-ins", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        sign_ins: [
          {
            id: "sign-this",
            label: "This browser",
            first_seen: 1_700_000_000,
            last_seen: 1_700_000_100,
            this_one: true,
          },
          {
            id: "sign-other",
            label: "Another browser",
            first_seen: 1_700_000_000,
            last_seen: 1_700_000_050,
            this_one: false,
          },
        ],
      }),
    });
  });
  await page.route("**/api/me/sign-ins/*/sign-out", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "signed_out", id: "sign-other", this_one: false }),
    });
  });
  await page.route("**/api/engagement/summary", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ badges: [], challenges: [] }),
    });
  });
  await page.route("**/api/year-in-review/**", async (route: Route) => {
    await route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Not ready" }) });
  });
  await page.route("**/api/devices", async (route: Route) => {
    if (route.request().method() !== "GET") {
      await route.fallback();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ devices: [] }),
    });
  });

  // Title pages tell the server they are open, so the film's disk is awake by the time Play is pressed.
  await page.route("**/api/playback/prepare", async (route: Route) => {
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ok: true }) });
  });
  await page.route("**/api/me/title-prefs/**", async (route: Route) => {
    const url = new URL(route.request().url());
    const match = url.pathname.match(/\/api\/me\/title-prefs\/([^/]+)$/);
    const ratingKey = decodeURIComponent(match ? match[1] : "");
    const userId = mockAccountUserId;
    if (route.request().method() === "PUT") {
      const body = (route.request().postDataJSON() || {}) as {
        audio_track?: string | null;
        subtitle_delay_s?: number | null;
      };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(putMockTitlePrefs(userId, ratingKey, body)),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(getMockTitlePrefs(userId, ratingKey)),
    });
  });
  await page.route("**/api/admin/plex-webhook/status", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        plex_connected: false,
        plex_pass_webhooks: null,
        registered: false,
        registered_origin: "",
        suggested_base_url: "",
        has_secret: false,
        last_seen_at: null,
        registered_at: null,
      }),
    });
  });

  await page.route("**/api/chat/threads**", async (route: Route) => {
    const request = route.request();
    const url = new URL(request.url());
    const method = request.method();

    if (method === "GET" && url.pathname.endsWith("/feedback")) {
      const parts = url.pathname.split("/");
      const sessionId = parts[parts.length - 2];
      const thread = mockThreads.get(sessionId);
      if (!thread) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Thread not found" }),
        });
        return;
      }
      const feedbackMap = mockFeedback.get(sessionId) || new Map();
      const items = [...feedbackMap.entries()].map(([messageId, feedback]) => ({
        id: `feedback-${messageId}`,
        message_id: messageId,
        session_id: sessionId,
        user_id: null,
        feedback,
        excerpt: "",
        created_at: nowSeconds(),
      }));
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ session_id: sessionId, items }),
      });
      return;
    }

    if (method === "GET" && url.pathname.endsWith("/messages")) {
      const parts = url.pathname.split("/");
      const sessionId = parts[parts.length - 2];
      const thread = mockThreads.get(sessionId);
      if (!thread) {
        await route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Thread not found" }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: sessionId,
          thread,
          messages: mockMessages.get(sessionId) || [],
        }),
      });
      return;
    }

    if (method === "GET") {
      const threads = [...mockThreads.values()].sort((a, b) => b.updated_at - a.updated_at);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(threads),
      });
      return;
    }

    if (method === "POST") {
      let title = "New conversation";
      try {
        const body = request.postDataJSON() as { thread_title?: string };
        title = body.thread_title || title;
      } catch {
        // ignore malformed bodies in tests
      }
      const sessionId = crypto.randomUUID().replace(/-/g, "");
      const thread = ensureMockThread(sessionId, title);
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ session_id: sessionId, ...thread }),
      });
      return;
    }

    await route.continue();
  });

  await page.route("**/api/chat", async (route: Route) => {
    const request = route.request();
    if (request.method() !== "POST") {
      await route.continue();
      return;
    }

    let message = "hello";
    let sessionId = crypto.randomUUID().replace(/-/g, "");
    try {
      const body = request.postDataJSON() as { message?: string; session_id?: string };
      message = body.message || message;
      sessionId = body.session_id || sessionId;
    } catch {
      // ignore malformed bodies in tests
    }

    const thread = ensureMockThread(sessionId);
    const now = nowSeconds();
    const userMessage: MockMessage = {
      id: `user-${now}`,
      role: "user",
      blocks: [{ type: "text", content: message }],
      created_at: now,
      lens_id: "general",
    };
    const assistantMessage: MockMessage = {
      id: `assistant-${now}`,
      role: "assistant",
      blocks: [{ type: "text", content: `Echo: ${message}` }],
      created_at: now + 1,
      lens_id: "general",
    };
    const history = mockMessages.get(sessionId) || [];
    history.push(userMessage, assistantMessage);
    mockMessages.set(sessionId, history);
    if (thread.thread_title === "New conversation") {
      thread.thread_title = message.slice(0, 60);
    }
    thread.preview = message;
    thread.message_count = history.length;
    thread.updated_at = now + 1;

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        session_id: sessionId,
        message: assistantMessage,
      }),
    });
  });

  await page.route("**/api/chat/stream**", async (route: Route) => {
    const request = route.request();
    if (!isChatStreamMethod(request.method())) {
      await route.continue();
      return;
    }
    const { message, sessionId } = chatStreamRequestParts(request);
    const thread = ensureMockThread(sessionId);
    const now = nowSeconds();
    const userMessage: MockMessage = {
      id: `user-${now}`,
      role: "user",
      blocks: [{ type: "text", content: message }],
      created_at: now,
      lens_id: "general",
    };
    const assistantMessage: MockMessage = {
      id: `assistant-${now}`,
      role: "assistant",
      blocks: [{ type: "text", content: `Echo: ${message}` }],
      created_at: now + 1,
      lens_id: "general",
    };
    const history = mockMessages.get(sessionId) || [];
    history.push(userMessage, assistantMessage);
    mockMessages.set(sessionId, history);
    if (thread.thread_title === "New conversation") {
      thread.thread_title = message.slice(0, 60);
    }
    thread.preview = message;
    thread.message_count = history.length;
    thread.updated_at = now + 1;

    const payload = {
      type: "done",
      session_id: sessionId,
      message: assistantMessage,
      pending_tokens: [],
    };
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: `event: done\ndata: ${JSON.stringify(payload)}\n\n`,
    });
  });

  await page.route("**/api/chat/messages/*/feedback", async (route: Route) => {
    const request = route.request();
    if (request.method() !== "POST") {
      await route.continue();
      return;
    }

    const parts = new URL(request.url()).pathname.split("/");
    const messageId = parts[parts.length - 2];
    let sessionId = "";
    let feedback: "helpful" | "not_helpful" = "helpful";
    try {
      const body = request.postDataJSON() as { session_id?: string; feedback?: "helpful" | "not_helpful" };
      sessionId = body.session_id || "";
      feedback = body.feedback || feedback;
    } catch {
      // ignore malformed bodies in tests
    }

    if (!mockFeedback.has(sessionId)) {
      mockFeedback.set(sessionId, new Map());
    }
    mockFeedback.get(sessionId)!.set(messageId, feedback);

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        saved: true,
        feedback: {
          id: `feedback-${messageId}`,
          message_id: messageId,
          session_id: sessionId,
          user_id: null,
          feedback,
          excerpt: "",
          created_at: nowSeconds(),
        },
      }),
    });
  });

  for (const service of ["llm", "plex", "radarr", "sonarr", "tmdb", "fanart", "opensubtitles", "tautulli", "seerr"]) {
    await page.route(`**/api/setup/test/${service}`, async (route: Route) => {
      let body: Record<string, unknown> = {};
      try {
        body = (route.request().postDataJSON() as Record<string, unknown>) ?? {};
      } catch {
        body = {};
      }
      // Successful mocked tests persist credentials the way complete_service_test does.
      persistMockedServiceTest(service, body);
      certifiedServices.add(service);

      const payload =
        service === "plex"
          ? { ok: true, message: "Plex verified", sections: MOCK_SECTIONS }
          : { ok: true, message: `${service} verified` };

      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(payload),
      });
    });
  }

  await page.route("**/api/setup/wizard", async (route: Route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }

    let response;
    let body: Record<string, any>;
    try {
      response = await route.fetch();
      body = await response.json();
    } catch {
      // Navigation can abort in-flight setup/wizard fetches during authz e2e.
      if (!route.request().isNavigationRequest()) {
        try {
          await route.abort();
        } catch {
          // already closed
        }
      }
      return;
    }
    body.certifications = body.certifications || {};
    for (const service of certifiedServices) {
      body.certifications[service] = certificationEntry(true);
    }
    if (certifiedServices.has("llm")) {
      body.steps.infrastructure.llm_verified = true;
    }
    if (certifiedServices.has("plex")) {
      body.steps.infrastructure.plex_verified = true;
      body.steps.dropdown_mapping.plex_verified = true;
    }
    if (certifiedServices.has("radarr")) {
      body.steps.infrastructure.radarr_verified = true;
    }
    if (certifiedServices.has("sonarr")) {
      body.steps.infrastructure.sonarr_verified = true;
    }

    if (forceWizardIncomplete) {
      body.onboarding_complete = false;
      if (body.current_step === -1) {
        if (!body.steps?.identity_seed?.complete) body.current_step = 0;
        else if (!body.steps?.infrastructure?.complete) body.current_step = 1;
        else body.current_step = 2;
      }
    }

    await route.fulfill({
      status: response.status(),
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });

  await page.route("**/api/plex/sections", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOCK_SECTIONS),
    });
  });

  await page.route("**/api/plex/machine-id", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ machine_id: "mock-plex-machine" }),
    });
  });

  await page.route("**/api/library/query**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total_matched: 142,
        returned: 25,
        offset: 0,
        has_more: true,
        items: [
          {
            id: 1,
            rating_key: "rk-alien",
            title: "Alien",
            year: 1979,
            media_type: "movie",
            in_library: true,
            genres: ["Horror", "Sci-Fi"],
            view_count: 2,
            tmdb_id: 348,
            poster_url: "",
            added_at: Math.floor(Date.now() / 1000) - 86400,
          },
        ],
      }),
    });
  });

  // Explore home uses the aggregated hub; keep per-rail mocks for section deep-links.
  await page.route("**/api/library/feeds/hub**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(mockExploreHubPayload()),
    });
  });

  await page.route("**/api/library/feeds/recently-added**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        feed: "recently-added",
        days: 30,
        total: 1,
        note: null,
        items: [MOCK_RECENTLY_ADDED_ITEM],
      }),
    });
  });

  await page.route("**/api/library/feeds/recent-releases**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        feed: "recent-releases",
        days: 90,
        total: 0,
        note: "No library titles released in the last 90 days.",
        items: [],
      }),
    });
  });

  await page.route("**/api/library/feeds/on-this-day**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        feed: "on-this-day",
        mode: "milestone_fallback",
        total: 1,
        note: "Showing milestone-year fallback.",
        items: [MOCK_ON_THIS_DAY_ITEM],
      }),
    });
  });

  await page.route("**/api/library/motifs**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        facet_type: "motif",
        returned: 2,
        facets: [
          { value: "creature feature", count: 4 },
          { value: "time loop", count: 2 },
        ],
      }),
    });
  });

  await page.route("**/api/library/facets**", async (route: Route) => {
    const url = new URL(route.request().url());
    const facetType = url.searchParams.get("facet_type") || "keyword";
    const facets =
      facetType === "keyword"
        ? [
            { value: "cyberpunk", count: 6 },
            { value: "time loop", count: 3 },
            { value: "heist", count: 2 },
          ]
        : [];
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        facet_type: facetType,
        returned: facets.length,
        facets,
      }),
    });
  });

  await page.route("**/api/library/neighbors/**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        item_id: 1,
        mode: "surprising",
        total: 1,
        note: null,
        items: [
          {
            id: 3,
            title: "The Thing",
            year: 1982,
            media_type: "movie",
            tmdb_id: 1091,
            poster_url: "",
            score: 0.7,
            surprise_score: 0.9,
          },
        ],
      }),
    });
  });

  await page.route("**/api/library/health", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total: 5000,
        unwatched_pct: 41.2,
        stale_adds: 88,
        rating_coverage_pct: 22.5,
      }),
    });
  });

  await page.route("**/api/title/**/neighbors**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], total: 0 }),
    });
  });

  await page.route("**/api/library/aggregate**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        group_by: "decade",
        total_matched: 142,
        buckets: [{ decade: "1970s", decade_start: 1970, decade_end: 1979, count: 142 }],
      }),
    });
  });

  await page.route("**/api/library/overview", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total: 5000,
        movies: 4200,
        shows: 800,
        decades: [{ decade: "1970s", decade_start: 1970, count: 142 }],
        top_genres: [{ genre: "Drama", count: 1868 }],
      }),
    });
  });

  await page.route("**/api/features", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: false,
          seerr_enabled: false,
          plex_collections_enabled: false,
          invite_only: true,
          open_auto_provision: false,
          live_channels_enabled: false,
          live_channels_ready: false,
          llm_configured: true,
        },
        auth_methods: [],
        auth: {
          mode: "disabled",
          plex_login_enabled: true,
          oidc_enabled: false,
          local_login_enabled: false,
        },
        seerr: { link_on_login: true, require_linked_user_for_requests: false },
      }),
    });
  });

  await page.route("**/api/watchlist**", async (route: Route) => {
    const request = route.request();
    const method = request.method();
    if (method === "GET") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [], count: 0 }),
      });
      return;
    }
    if (method === "POST") {
      const body = request.postDataJSON() as { title?: string; media_type?: string; tmdb_id?: number };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: "mock-pin-1",
          user_id: null,
          title: body.title || "Mock title",
          media_type: body.media_type || "movie",
          tmdb_id: body.tmdb_id ?? null,
          tvdb_id: null,
          created_at: nowSeconds(),
        }),
      });
      return;
    }
    if (method === "DELETE") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ removed: true }),
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/api/persona/typing-phrases", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ phrases: ["Curator is thinking…", "Curator is weighing the options…"] }),
    });
  });

  await page.route("**/api/preferences", async (route: Route) => {
    if (route.request().method() === "POST") {
      const body = (route.request().postDataJSON() || {}) as Record<string, unknown>;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ ok: true, ...body }),
      });
      return;
    }
    await route.continue();
  });

  await page.route("**/api/persona/ui-copy", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        typing_phrases: ["Thinking…", "Looking through the shelves…"],
        composer_placeholders: [],
        welcome_greeting: "",
        welcome_starters: [],
        review_prompt_templates: {},
        accent_hue: "",
        job_status_phrases: [],
        preset_tagline: "",
        preset_name: "",
      }),
    });
  });

  await page.route("**/api/library/tv/progress**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        group_by: "show",
        returned: 1,
        buckets: [
          {
            show_title: "The Wire",
            total_episodes: 60,
            watched_episodes: 30,
            unwatched_episodes: 30,
            completion_percent: 50.0,
          },
        ],
      }),
    });
  });

  await page.route("**/api/settings", async (route: Route) => {
    const method = route.request().method();
    if (method === "GET") {
      try {
        const response = await route.fetch();
        const body = (await response.json()) as Record<string, unknown>;
        await route.fulfill({
          status: response.status(),
          contentType: "application/json",
          body: JSON.stringify(mergeSettingsWithMockOverlay(body)),
        });
      } catch {
        if (!route.request().isNavigationRequest()) {
          try {
            await route.abort();
          } catch {
            // already closed
          }
        }
      }
      return;
    }

    if (method !== "PUT") {
      await route.continue();
      return;
    }

    let body: Record<string, unknown> = {};
    try {
      body = (route.request().postDataJSON() as Record<string, unknown>) ?? {};
    } catch {
      body = {};
    }

    // Keep overlay in sync with PUT so a later GET after Verify still shows key_set.
    if (nonEmptyString(body.llm_api_key)) mockSettingsOverlay.llm_api_key_set = true;
    if (nonEmptyString(body.llm_provider)) mockSettingsOverlay.llm_provider = nonEmptyString(body.llm_provider);
    if (nonEmptyString(body.llm_base_url)) mockSettingsOverlay.llm_base_url = nonEmptyString(body.llm_base_url);
    if (nonEmptyString(body.llm_model)) mockSettingsOverlay.llm_model = nonEmptyString(body.llm_model);
    if (nonEmptyString(body.plex_url)) mockSettingsOverlay.plex_url = nonEmptyString(body.plex_url);
    if (nonEmptyString(body.plex_token)) mockSettingsOverlay.plex_token_set = true;
    if (nonEmptyString(body.radarr_url)) mockSettingsOverlay.radarr_url = nonEmptyString(body.radarr_url);
    if (nonEmptyString(body.radarr_api_key)) mockSettingsOverlay.radarr_api_key_set = true;
    if (nonEmptyString(body.sonarr_url)) mockSettingsOverlay.sonarr_url = nonEmptyString(body.sonarr_url);
    if (nonEmptyString(body.sonarr_api_key)) mockSettingsOverlay.sonarr_api_key_set = true;
    if (nonEmptyString(body.tmdb_api_key)) mockSettingsOverlay.tmdb_api_key_set = true;
    if (nonEmptyString(body.fanart_api_key)) mockSettingsOverlay.fanart_api_key_set = true;
    if (nonEmptyString(body.opensubtitles_api_key)) mockSettingsOverlay.opensubtitles_api_key_set = true;
    if (nonEmptyString(body.opensubtitles_username))
      mockSettingsOverlay.opensubtitles_username = nonEmptyString(body.opensubtitles_username);
    if (nonEmptyString(body.opensubtitles_password)) mockSettingsOverlay.opensubtitles_password_set = true;
    if (nonEmptyString(body.tautulli_url)) mockSettingsOverlay.tautulli_url = nonEmptyString(body.tautulli_url);
    if (nonEmptyString(body.tautulli_api_key)) mockSettingsOverlay.tautulli_api_key_set = true;

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(
        mergeSettingsWithMockOverlay({
          ...body,
          llm_api_key_set: Boolean(body.llm_api_key) || Boolean(mockSettingsOverlay.llm_api_key_set),
          plex_token_set: Boolean(body.plex_token) || Boolean(mockSettingsOverlay.plex_token_set),
          radarr_api_key_set:
            Boolean(body.radarr_api_key) || Boolean(mockSettingsOverlay.radarr_api_key_set),
          sonarr_api_key_set:
            Boolean(body.sonarr_api_key) || Boolean(mockSettingsOverlay.sonarr_api_key_set),
          tmdb_api_key_set: Boolean(body.tmdb_api_key) || Boolean(mockSettingsOverlay.tmdb_api_key_set),
          fanart_api_key_set:
            Boolean(body.fanart_api_key) || Boolean(mockSettingsOverlay.fanart_api_key_set),
          opensubtitles_api_key_set:
            Boolean(body.opensubtitles_api_key) || Boolean(mockSettingsOverlay.opensubtitles_api_key_set),
          opensubtitles_password_set:
            Boolean(body.opensubtitles_password) || Boolean(mockSettingsOverlay.opensubtitles_password_set),
          tautulli_api_key_set:
            Boolean(body.tautulli_api_key) || Boolean(mockSettingsOverlay.tautulli_api_key_set),
        }),
      ),
    });
  });

  await page.route("**/api/settings/secrets/reveal", async (route: Route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    let body: { field?: string } = {};
    try {
      body = (route.request().postDataJSON() as { field?: string }) ?? {};
    } catch {
      body = {};
    }
    const field = String(body.field || "");
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ field, value: `mock-revealed-${field}` }),
    });
  });
}

export async function mockChatFailure(page: Page, detail = "LLM provider unavailable") {
  await page.route("**/api/chat", async (route: Route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail }),
    });
  });
  await page.route("**/api/chat/stream**", async (route: Route) => {
    if (!isChatStreamMethod(route.request().method())) {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail }),
    });
  });
}

export async function mockServiceFailure(page: Page, service: string, message = "Connection failed") {
  // A failed test must not touch mockSettingsOverlay — same as the server.
  certifiedServices.delete(service);
  await page.route(`**/api/setup/test/${service}`, async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ ok: false, message }),
    });
  });
}

/** Mirrors `GET /api/features` household flags used by mocked e2e. */
export type FeatureFlags = {
  multi_user_enabled?: boolean;
  seerr_enabled?: boolean;
  plex_collections_enabled?: boolean;
  invite_only?: boolean;
  open_auto_provision?: boolean;
  live_channels_enabled?: boolean;
  live_channels_ready?: boolean;
  /** EXP-013: `/` lands on Explore regardless. Still useful for Chat honesty banners. */
  llm_configured?: boolean;
};

type MockFeaturesOptions = FeatureFlags & {
  /** Override auth_methods when multi-user is on (default: ["plex"]). */
  auth_methods?: string[];
  oidc_enabled?: boolean;
  local_login_enabled?: boolean;
  oidc_provider_name?: string;
  auth_mode?: string;
  /** Top-level `/api/features` capabilities map (e.g. `{ device_code: 1 }`). */
  capabilities?: Record<string, number>;
  /** Top-level `/api/features` setup_state (`active` | `setup`). */
  setup_state?: string;
  /** Top-level `/api/features` setup_reminder flag for unfinished owner setups. */
  setup_reminder?: boolean;
  owner_code_reminder?: boolean;
  /** The signed-in profile as /api/features reports it (e.g. `{ role: "owner" }`). */
  user?: Record<string, unknown>;
};

export async function mockFeatures(page: Page, features: MockFeaturesOptions = {}) {
  const multiUser = Boolean(features.multi_user_enabled);
  const {
    auth_methods: authMethodsOverride,
    oidc_enabled: oidcEnabledOverride,
    local_login_enabled: localLoginOverride,
    oidc_provider_name: oidcProviderName,
    auth_mode: authModeOverride,
    capabilities: capabilitiesOverride,
    setup_state: setupStateOverride,
    setup_reminder: setupReminderOverride,
    owner_code_reminder: ownerCodeReminder,
    user: featuresUser,
    ...featureFlags
  } = features;
  const localLogin = Boolean(localLoginOverride);
  const oidcEnabled = Boolean(oidcEnabledOverride);
  const authMethods =
    authMethodsOverride ??
    (multiUser
      ? [
          "plex",
          ...(localLogin ? ["local"] : []),
          ...(oidcEnabled ? ["oidc"] : []),
        ]
      : []);
  await page.route("**/api/features", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        features: {
          multi_user_enabled: false,
          seerr_enabled: false,
          plex_collections_enabled: false,
          invite_only: true,
          open_auto_provision: false,
          live_channels_enabled: false,
          live_channels_ready: false,
          llm_configured: true,
          ...featureFlags,
        },
        auth_methods: authMethods,
        auth: {
          mode: authModeOverride ?? (multiUser ? "plex" : "disabled"),
          plex_login_enabled: true,
          oidc_enabled: oidcEnabled,
          local_login_enabled: localLogin,
          oidc_provider_name: oidcProviderName || "SSO",
        },
        seerr: { link_on_login: true, require_linked_user_for_requests: false },
        ...(capabilitiesOverride ? { capabilities: capabilitiesOverride } : {}),
        ...(setupStateOverride ? { setup_state: setupStateOverride } : {}),
        ...(setupReminderOverride !== undefined ? { setup_reminder: setupReminderOverride } : {}),
        ...(ownerCodeReminder ? { owner_code_reminder: true } : {}),
        ...(featuresUser ? { user: featuresUser } : {}),
      }),
    });
  });
}

/** Household On now + /live guide payloads for dual-watch smoke tests. */
export async function mockLiveChannelsHousehold(
  page: Page,
  {
    enabled = true,
    ready = true,
    channels,
  }: {
    enabled?: boolean;
    ready?: boolean;
    channels?: Array<Record<string, unknown>>;
  } = {},
) {
  const now = Math.floor(Date.now() / 1000);
  const defaultChannels = [
    {
      id: "ch-noir",
      name: "Noir Alley",
      number: 100,
      now: {
        title: "The Big Sleep",
        start: now - 1800,
        stop: now + 5400,
        percent: 25,
        seconds_elapsed: 1800,
        seconds_remaining: 5400,
      },
      next: { title: "Chinatown", start: now + 5400, stop: now + 10800 },
    },
  ];
  const list = Array.isArray(channels) ? channels : defaultChannels;

  await page.route("**/api/live-channels/on-now**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        enabled,
        ready,
        reason: ready ? "" : "tunarr_unreachable",
        count: ready ? list.length : 0,
        channels: ready ? list : [],
        plex_hint: "Also in Plex → Live TV",
      }),
    });
  });

  await page.route("**/api/live-channels/guide**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        enabled,
        ready,
        reason: ready ? "" : "tunarr_unreachable",
        windowStart: now - 1800,
        windowEnd: now + 6 * 3600,
        channels: ready
          ? list.map((ch) => ({
              id: ch.id,
              name: ch.name,
              number: ch.number,
              programs: [
                {
                  title: (ch.now as { title?: string } | undefined)?.title || "Now",
                  start: now - 1800,
                  stop: now + 5400,
                  isFlex: false,
                },
                {
                  title: (ch.next as { title?: string } | undefined)?.title || "Next",
                  start: now + 5400,
                  stop: now + 10800,
                  isFlex: false,
                },
              ],
            }))
          : [],
      }),
    });
  });

  await page.route("**/api/plex/machine-id**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ machine_id: "mock-plex-machine" }),
    });
  });

  // Delight package: no shared preroll in mocks; weather channel stays local.
  await page.route("**/api/preroll/next**", async (route: Route) => {
    await route.fulfill({ status: 204, body: "" });
  });
  await page.route("**/api/admin/preroll", async (route: Route) => {
    const current = {
      play: { enabled: true, clips: "", members_can_skip: false },
      live: { enabled: true, clips: "" },
      status: {
        folder: "/preroll",
        files_found: 2,
        files_readable: 2,
        last_scan_at: 0,
        last_scan_error: "",
        subfolders: [],
      },
    };
    if (route.request().method() === "PUT") {
      const body = (route.request().postDataJSON() || {}) as {
        play?: Record<string, unknown>;
        live?: Record<string, unknown>;
      };
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          ...current,
          play: { ...current.play, ...(body.play || {}) },
          live: { ...current.live, ...(body.live || {}) },
        }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(current),
    });
  });
  await page.route("**/api/live/weather**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        enabled: true,
        place: "Testville",
        latitude: 41.88,
        longitude: -87.63,
        location_source: "household",
        household_place: "Testville",
        country: "US",
        is_us: true,
        error: "",
        boards: {
          current: { temp: 70, feels_like: 70, code: 0, sky: "Clear", wind: 5, wind_dir: "S", humidity: 40 },
          hourly: [{ time: "2026-11-04T23:00", label: "11 PM", temp: 69, code: 0, sky: "Clear", precip: 0 }],
          five_day: [
            { date: "2026-11-05", weekday: "THU", weekday_name: "Thursday", high: 72, low: 55, code: 0, sky: "Clear", precip: 5 },
          ],
          alerts: { supported: true, items: [] },
        },
        segments: [
          { id: "current", label: "Right now" },
          { id: "hourly", label: "Next 12 hours" },
          { id: "five_day", label: "5-day outlook" },
        ],
        local_on_the_8s: ["current", "overview", "hourly"],
        scripts: { current: [{ text: "Test forecast.", source: "template", audio_url: "" }] },
        scripts_version: 1,
        chyron: [{ group: "NOW", text: "NOW 70° Clear" }],
        chyron_summary: "Now 70 degrees and clear.",
        headlines: { status: "pending", scopes: [] },
        music: { tracks: [], note: "No soundtrack — the forecast plays without music." },
        muzak: null,
        muzak_note: "No soundtrack — the forecast plays without music.",
        narration: { enabled: false, ready: false },
        voiceover: "Test forecast.",
        egress: [{ host: "api.open-meteo.com", purpose: "test" }],
        preroll_root_found: false,
        intro_preroll: null,
      }),
    });
  });
}

export async function mockSetupStatus(
  page: Page,
  {
    radarrOk = false,
    sonarrOk = false,
    onboardingComplete = true,
  }: { radarrOk?: boolean; sonarrOk?: boolean; onboardingComplete?: boolean } = {},
) {
  await page.route("**/api/setup/status", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        onboarding_complete: onboardingComplete,
        ready_to_curate: true,
        checks: {
          plex: { ok: true, message: "Configured" },
          radarr: { ok: radarrOk, message: radarrOk ? "Configured" : "Optional for movie adds." },
          sonarr: { ok: sonarrOk, message: sonarrOk ? "Configured" : "Optional for TV adds." },
          tmdb: { ok: true, message: "Configured" },
          llm: { ok: true, message: "Configured" },
        },
      }),
    });
  });
}

export async function mockAuthUnauthenticated(page: Page) {
  await page.route("**/api/auth/me", async (route: Route) => {
    await route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Not authenticated" }),
    });
  });
}

export async function mockAuthUser(page: Page, user = { id: "user-1", display_name: "Test User", role: "owner" }) {
  await page.route("**/api/auth/me", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ user }),
    });
  });
}

export async function mockPlexLogin(page: Page, user = { id: "user-1", display_name: "Test User", role: "owner" }) {
  let authenticated = false;
  let pinAuthorized = false;

  await page.route("**/api/auth/**", async (route: Route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const method = route.request().method();

    if (method === "POST" && path.endsWith("/api/auth/plex/pin")) {
      pinAuthorized = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          id: 42,
          code: "TEST",
          auth_url: "https://app.plex.tv/auth/#!?clientID=test&code=TEST",
          expires_in: 1800,
        }),
      });
      return;
    }

    if (method === "GET" && /\/api\/auth\/plex\/pin\/\d+$/.test(path)) {
      if (!pinAuthorized) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ authenticated: false, pending: true }),
        });
        return;
      }
      authenticated = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ user, authenticated: true, pending: false }),
      });
      return;
    }

    if (method === "GET" && path.endsWith("/api/auth/me")) {
      if (!authenticated) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Not authenticated" }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ user }),
      });
      return;
    }

    await route.continue();
  });
}

/** Mock local username/password login (POST /api/auth/local/login + /api/auth/me). */
export async function mockLocalLogin(
  page: Page,
  user = { id: "user-local", display_name: "Local User", role: "owner" },
) {
  let authenticated = false;

  await page.route("**/api/auth/**", async (route: Route) => {
    const url = new URL(route.request().url());
    const path = url.pathname;
    const method = route.request().method();

    if (method === "POST" && path.endsWith("/api/auth/local/login")) {
      authenticated = true;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ user, authenticated: true }),
      });
      return;
    }

    if (method === "GET" && path.endsWith("/api/auth/me")) {
      if (!authenticated) {
        await route.fulfill({
          status: 401,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Not authenticated" }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ user }),
      });
      return;
    }

    await route.continue();
  });
}

/** Mock OIDC authorize bootstrap (does not complete the browser redirect). */
export async function mockOidcAuthorize(
  page: Page,
  authorizeUrl = "https://idp.example.test/authorize?client_id=projectionist",
) {
  await page.route("**/api/auth/oidc/authorize**", async (route: Route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ authorize_url: authorizeUrl }),
    });
  });
}

/** Mock GET /api/jobs (and optional library stats) for Config sync progress UI. */
export async function mockLibrarySyncJobs(
  page: Page,
  jobs: Array<Record<string, unknown>> = [],
  stats: { movies?: number; shows?: number; last_sync?: unknown } | null = {
    movies: 12,
    shows: 3,
    last_sync: null,
  },
) {
  await page.route("**/api/jobs**", async (route: Route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(jobs),
    });
  });

  if (stats !== null) {
    await page.route("**/api/library/stats", async (route: Route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(stats),
      });
    });
  }
}

export function runningLibrarySyncJob(overrides: Record<string, unknown> = {}) {
  return {
    id: "sync-job-1",
    job_type: "library_sync",
    status: "running",
    created_at: Date.now() / 1000,
    started_at: Date.now() / 1000,
    finished_at: null,
    summary: {},
    progress: {
      phase: "movies",
      label: "Scanning movies",
      current: 120,
      total: 500,
      percent: 18,
      message: "Scanning Plex movies…",
    },
    error: null,
    ...overrides,
  };
}

function sseDonePayload(sessionId: string, message: Record<string, unknown>, pendingTokens: unknown[] = []) {
  const payload = {
    type: "done",
    session_id: sessionId,
    message,
    pending_tokens: pendingTokens,
  };
  return `event: done\ndata: ${JSON.stringify(payload)}\n\n`;
}

/** Override the default echo stream with a custom assistant message (SSE done event). */
export async function mockChatStreamMessage(
  page: Page,
  buildMessage: (sessionId: string) => Record<string, unknown>,
) {
  await page.route("**/api/chat/stream**", async (route: Route) => {
    const request = route.request();
    if (!isChatStreamMethod(request.method())) {
      await route.continue();
      return;
    }
    const { sessionId } = chatStreamRequestParts(request);
    await route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: sseDonePayload(sessionId, buildMessage(sessionId)),
    });
  });
}

export async function mockReviewConflictChat(page: Page) {
  await mockChatStreamMessage(page, () => ({
    id: "assistant-conflict",
    role: "assistant",
    blocks: [
      { type: "text", content: "Saved your review locally. Plex has a different rating — choose below." },
      {
        type: "plex_rating_conflict",
        payload: {
          review: {
            title: "Inception",
            media_type: "movie",
            stars: 5,
            rating_key: "rk-1",
            tmdb_id: 27205,
          },
          plex_stars: 3,
          submitted_stars: 5,
        },
      },
    ],
    created_at: Math.floor(Date.now() / 1000),
    lens_id: "general",
  }));
}
