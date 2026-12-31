/**
 * SPA payload types for JSON the UI actually reads.
 * Wire JSON is `unknown` at `api()`; wrappers and callers narrow to these.
 * Intersect with JsonObject so extra fields the UI already reads stay accessible.
 */

export type JsonObject = {
  // Converted JS reads heterogeneous JSON; indexed fields must stay open.
  [key: string]: any;
};

/** Converted JS helper arg: wire JSON is untyped; callee narrows. */
export type JsParam = any;

export type MediaType = "movie" | "show" | "episode" | "collection" | "tv" | string;

export type PlaybackAudioTrack = {
  id: string;
  index?: number;
  language?: string;
  language_code?: string;
  channels?: number;
  channel_layout?: string;
  codec?: string;
  title?: string;
  default?: boolean;
  selected?: boolean;
  needs_transcode?: boolean;
  status?: string;
  ready?: boolean;
};

/** Named-bridge poster why-line (XC-01). Pipeline labels are not this. */
export type RecommendationExplanation = JsonObject & {
  kind?: string;
  sentence?: string;
};

export type RecommendationWhy = JsonObject & {
  explanation?: RecommendationExplanation;
  sentence?: string;
};

/** Poster/card `reason` may be a sentence string or a why object. */
export type RecommendationReason =
  string | RecommendationWhy | RecommendationExplanation | null | undefined;

export type LibraryItem = JsonObject & {
  id?: string | number;
  rating_key?: string | number | null;
  play_rating_key?: string | number | null;
  plex_rating_key?: string | number | null;
  tmdb_id?: number | string | null;
  tvdb_id?: number | string | null;
  title?: string;
  year?: number | string | null;
  media_type?: MediaType;
  poster_url?: string;
  in_library?: boolean;
  in_radarr?: boolean;
  in_sonarr?: boolean;
  already_queued?: boolean;
  watch_state?: string;
  view_count?: number | null;
  view_offset_ms?: number | null;
  duration_ms?: number | null;
  last_viewed_at?: string | null;
  total_episode_count?: number | null;
  unwatched_episode_count?: number | null;
  resume_label?: string;
  explanation?: RecommendationExplanation;
  why?: RecommendationReason;
  card_kind?: string;
  locked?: boolean;
  youth_ask?: boolean;
  above_limit_label?: string;
  content_rating?: string;
  continue_season?: number | null;
  continue_episode?: number | null;
  continue_episode_title?: string;
  season?: number | null;
  episode?: number | null;
};

export type ChatActionTarget = {
  type?: string;
  id?: string;
  label?: string;
  url?: string;
};

export type ChatActionResult = {
  type: string;
  status?: "ok" | "error" | string;
  label?: string;
  target?: ChatActionTarget;
};

export type ChatBlock = JsonObject & {
  type?: string;
  content?: string;
  items?: LibraryItem[];
  action?: ChatActionResult;
};

export type ChatMessage = JsonObject & {
  id?: string;
  role?: string;
  content?: string;
  blocks?: ChatBlock[];
  actions?: ChatActionResult[];
  action?: ChatActionResult;
  created_at?: string | number;
  session_id?: string;
};

export type ChatThread = JsonObject & {
  id: string;
  session_id: string;
  title?: string;
  thread_title?: string;
  preview?: string;
  message_count?: number;
  created_at?: string | number;
  updated_at?: string | number;
  persona_id?: string;
  context_label?: string;
  context_hash?: string;
};

export type Persona = JsonObject & {
  id?: string;
  is_default?: boolean;
  curator_name?: string;
  persona_ui?: JsonObject;
};

export type ChatContext = JsonObject & {
  context_hash?: string;
  inferred_label?: string;
};

export type ChatPageContextType = "title" | "person" | "channel" | "episode" | "page";

export type ChatPageContext = {
  type: ChatPageContextType;
  id: string;
  title?: string;
  position_s?: number;
};

export type PlaybackQualityId = "original" | "1080p" | "720p" | "480p";

export type PlaybackQualityStep = {
  id: PlaybackQualityId | string;
  label: string;
  short_label: string;
  height?: number | null;
  bitrate_kbps?: number | null;
  resolution?: string | null;
};

export type PlaybackQualityMetadata = {
  current: string;
  source_summary: string;
  delivery: "remux" | "direct" | "transcode" | string;
  summary: string;
  available: PlaybackQualityStep[];
};

export type PlaybackSubtitlePosition = "bottom" | "top";
export type PlaybackSubtitleSize = "small" | "medium" | "large";
export type PlaybackSubtitleColor = "white" | "yellow" | "cyan" | "green";
export type PlaybackSubtitleBackground = "box" | "solid" | "outline";
export type PlaybackDefaultQuality = "auto" | "original" | "2160p" | "1080p" | "720p" | "480p";
export type AutoplayCountdownSeconds = 5 | 8 | 15;

export type PlaybackPrefs = {
  subtitles_default: boolean;
  subtitle_language: string;
  subtitle_position: PlaybackSubtitlePosition;
  subtitle_size: PlaybackSubtitleSize;
  subtitle_color: PlaybackSubtitleColor;
  subtitle_background: PlaybackSubtitleBackground;
  audio_language: string;
  autoplay_next: boolean;
  autoplay_countdown_s: AutoplayCountdownSeconds;
  still_watching_after: number;
  default_quality: PlaybackDefaultQuality;
  /** False until the member picks one: players then keep their own default. */
  default_quality_set?: boolean;
};

export type PlaybackPrefsPatch = Partial<PlaybackPrefs>;

export type AuthUser = JsonObject & {
  id?: string;
  username?: string;
  role?: string;
  is_youth?: boolean;
  youth_above_limit?: string;
  youth_max_rating?: string;
  youth_owner_name?: string;
  disabled?: boolean;
  playback?: Partial<PlaybackPrefs>;
};

export type FeatureFlags = JsonObject & {
  multi_user_enabled?: boolean;
  seerr_enabled?: boolean;
  plex_collections_enabled?: boolean;
  live_channels_enabled?: boolean;
  live_channels_ready?: boolean;
  access_requests_enabled?: boolean;
  agent_may_mutate_personal_data?: boolean;
  invite_only?: boolean;
  open_auto_provision?: boolean;
  ephemeral_collection_gc_enabled?: boolean;
  ephemeral_collection_gc_dry_run?: boolean;
};

export type Features = JsonObject & {
  features?: FeatureFlags;
  request_path?: string;
  setup_state?: string;
  setup_reminder?: boolean;
  auth_methods?: string[] | Record<string, unknown>;
  oidc_provider_name?: string;
  household_domain?: string;
  user?: AuthUser | null;
  arr?: Record<string, boolean | undefined>;
  notifications?: JsonObject & {
    channels?: unknown;
    mail_configured?: boolean;
  };
  auth?: JsonObject & { oidc_provider_name?: string };
};

export type JobProgress = JsonObject & {
  percent?: number;
  phase?: string;
  message?: string;
  label?: string;
  current?: number;
  total?: number;
};

export type Job = JsonObject & {
  id?: string;
  status?: string;
  job_type?: string;
  type?: string;
  error?: string;
  progress?: JobProgress;
};

export type HubRail = JsonObject & {
  feed?: string;
  items?: LibraryItem[];
  total?: number;
  note?: string | null;
  pending?: boolean;
};

/** Explore (and similar) hub payloads: `warming` must stay a server flag. */
export type HubWarming = JsonObject & {
  warming?: boolean;
};

export type ExploreHubPayload = HubWarming & {
  rails?: Record<string, HubRail | undefined>;
};

export type AuthMe = JsonObject & {
  authenticated?: boolean;
  user?: AuthUser | null;
};

export type QueryParams = Record<string, string | number | boolean | null | undefined>;

export type ApiError = Error & {
  status?: number;
  code?: string;
  conflict?: unknown;
  body?: unknown;
};

export type NotificationPrefKind =
  | "curator_note"
  | "weekly_letter"
  | "arrival"
  | "new_in_collection"
  | "household_message"
  | "security";

export type NotificationPrefChannel = "app" | "email" | "push";

export type NotificationChannelRow = Record<NotificationPrefChannel, boolean>;

export type NotificationPrefsMatrix = Record<NotificationPrefKind, NotificationChannelRow>;

export type NotificationPrefsResponse = {
  prefs: NotificationPrefsMatrix;
  locked: Partial<Record<NotificationPrefKind, NotificationPrefChannel[]>>;
  channels: {
    email_configured: boolean;
    push_configured: boolean;
    web_push?: boolean;
  };
  push?: {
    public_key: string;
    missed: boolean;
    subscribed: boolean;
  };
};

export type TestPushResponse = {
  ok: boolean;
  status: "sent" | "not_configured" | "unavailable";
  notified?: number;
  detail: string;
};

export type WeeklyLetterPreviewResponse = {
  empty?: boolean;
  message?: string;
  layout?: string;
  label?: string;
  subject?: string;
  preheader?: string;
  html?: string;
  text?: string;
};

export type FirstRunSetupStep = "plex" | "libraries" | "invite" | "done";

export type SetupLibraryRole = "movies" | "tv" | "kids" | "other";

export type FirstRunLibrarySelection = {
  key: string;
  title: string;
  role: SetupLibraryRole;
  youth_safe?: boolean;
  item_count?: number | null;
  path?: string;
};

export type FirstRunSetupState = {
  step: FirstRunSetupStep;
  skipped: FirstRunSetupStep[];
  completed: boolean;
  dismissed: boolean;
  reminder: boolean;
  already_configured: boolean;
  steps: {
    plex: {
      complete: boolean;
      required: boolean;
      skipped: boolean;
      connected: boolean;
      verified: boolean;
      server_url: string;
    };
    libraries: {
      complete: boolean;
      required: boolean;
      skipped: boolean;
      movie_section: string;
      tv_section: string;
      kids_section: string;
      selected: FirstRunLibrarySelection[];
    };
    curator: {
      complete: boolean;
      required: boolean;
      skipped: boolean;
      llm_configured: boolean;
      llm_provider: string;
      curator_name: string;
    };
    invite: {
      complete: boolean;
      required: boolean;
      skipped: boolean;
      member_count: number;
      invite_count: number;
    };
    extras: {
      tmdb_configured: boolean;
      radarr_configured: boolean;
      sonarr_configured: boolean;
    };
  };
};

export type FirstRunSetupUpdatePayload = {
  step?: FirstRunSetupStep;
  skip?: boolean;
  complete?: boolean;
  dismiss_reminder?: boolean;
  plex_url?: string;
  plex_token?: string;
  movie_section?: string;
  tv_section?: string;
  kids_section?: string;
  selected_libraries?: FirstRunLibrarySelection[];
  curator_name?: string;
  tmdb_api_key?: string;
  invite_reviewed?: boolean;
};

export type SubtitleTrackSource = "embedded" | "sidecar" | "opensubtitles" | "plex";

export type SubtitleStreamRow = JsonObject & {
  id: string;
  language?: string;
  language_code?: string;
  title?: string;
  display_title?: string;
  label?: string;
  format?: string;
  key?: string;
  forced?: boolean;
  hearing_impaired?: boolean;
  selected?: boolean;
  default?: boolean;
  external?: boolean;
  searchable?: boolean;
  cached?: boolean;
  renderable?: boolean;
  image?: boolean;
  proxy_url?: string;
  unavailable_reason?: string;
  source?: SubtitleTrackSource | string;
  hash_match?: boolean;
  fps_adjusted?: number | null;
};

export type LibrarySubtitlesResponse = JsonObject & {
  ok?: boolean;
  rating_key?: string;
  streams?: SubtitleStreamRow[];
  preferred_languages?: string[];
  has_preferred?: boolean;
  message?: string;
  reason?: string;
  media_type?: string;
  title_language?: string;
  household_language?: string;
  opensubtitles_configured?: boolean;
};

/** One file from "Find more subtitles…". `id` is opaque. */
export type SubtitleSearchResult = {
  id: string;
  name: string;
  source: string;
  language: string;
  language_code: string;
  hearing_impaired: boolean;
  hash_match: boolean;
};

export type SubtitleSearchResponse = {
  ok: boolean;
  rating_key: string;
  results: SubtitleSearchResult[];
  reason: string;
  message: string;
};

export type SubtitleChoiceResponse = {
  ok: boolean;
  rating_key: string;
  /** The track to switch to. Empty while Plex is still getting the file. */
  stream_id: string;
  streams: SubtitleStreamRow[];
  preferred_languages: string[];
  reason: string;
  message: string;
};

export type EngineSubtitleTrackRow = JsonObject & {
  id: string;
  language?: string;
  label?: string;
  default?: boolean;
  source: SubtitleTrackSource | string;
  hash_match: boolean;
  fps_adjusted: number | null;
};

export type YearInReviewTitleEntry = {
  rating_key?: string | null;
  media_type: "movie" | "show" | string;
  tmdb_id?: number | null;
  tvdb_id?: number | null;
  title: string;
  year?: number | null;
  poster_url?: string | null;
  content_rating?: string | null;
  in_library?: boolean;
  stars?: number | null;
  minutes?: number | null;
  completions?: number;
  is_rewatch?: boolean;
};

export type YearInReviewGenreEntry = {
  name: string;
  count: number;
  share_pct: number;
  prev_count: number;
  prev_rank: number | null;
};

export type YearInReviewOverviewCard = {
  hours_watched: number;
  hours_label: string;
  headline_accent: string;
  titles_finished: number;
  unique_titles: number;
  movies_finished: number;
  episodes_finished: number;
  shows_watched: number;
  favorite_year: number | null;
  favorite_year_label: string;
  live_nights: number;
  top_genre: string | null;
  genre_change: string;
  curator_quote: string;
  curator_name: string;
  top_posters: YearInReviewTitleEntry[];
};

export type YearInReviewTopTitlesCard = {
  headline: string;
  headline_accent: string;
  subtitle: string;
  items: YearInReviewTitleEntry[];
  total_movies: number;
  total_shows: number;
  total_episodes: number;
  rewatch_count: number;
};

export type YearInReviewGenreShiftCard = {
  top_genre: string | null;
  top_genre_count: number;
  previous_rank: number | null;
  rank_delta: number | null;
  previous_top_genre: string | null;
  genre_change: string;
  genres: YearInReviewGenreEntry[];
};

export type YearInReviewLiveNightsCard = {
  live_nights: number;
  live_hours: number;
  top_channel: string | null;
  headline_accent: string;
  note: string;
};

export type YearInReviewHouseholdCard = {
  household_hours: number;
  household_titles_count: number;
  active_members_count: number;
  together_nights: number;
  note: string;
};

export type YearInReviewRecommendation = {
  rating_key?: string | null;
  media_type: "movie" | "show" | string;
  tmdb_id?: number | null;
  tvdb_id?: number | null;
  title: string;
  year?: number | null;
  runtime_minutes?: number | null;
  genres?: string[];
  poster_url?: string | null;
  content_rating?: string | null;
  in_library?: boolean;
  reason?: string;
};

export type YearInReviewNextYearCard = {
  headline: string;
  headline_accent: string;
  subtitle: string;
  recommendations: YearInReviewRecommendation[];
};

export type YearInReviewCards = {
  overview: YearInReviewOverviewCard;
  top_titles: YearInReviewTopTitlesCard;
  genre_shift: YearInReviewGenreShiftCard;
  live_nights: YearInReviewLiveNightsCard;
  household_together: YearInReviewHouseholdCard;
  next_year: YearInReviewNextYearCard;
};

export type YearInReviewResponse = JsonObject & {
  year: number;
  status: "ready" | "tease" | "empty" | "not_open_yet" | string;
  available: boolean;
  window_open?: boolean;
  opens_on?: string;
  availability_reason?: string | null;
  member_name?: string;
  generated_at?: string | null;
  cards?: YearInReviewCards | null;
  reel?: JsonObject | null;
};
