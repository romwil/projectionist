"""Pydantic schemas for API and agent payloads."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from projectionist.connectors.plex import normalize_stars


MediaType = Literal["movie", "show"]


class TitleCard(BaseModel):
    media_type: MediaType
    title: str
    year: Optional[int] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    rating_key: Optional[str] = None
    poster_url: str = ""
    backdrop_url: str = ""
    overview: str = ""
    rating: Optional[float] = None
    genres: List[str] = Field(default_factory=list)
    in_library: bool = False
    in_radarr: bool = False
    in_sonarr: bool = False
    # When set, the UI should show this instead of a dead Add button (e.g. show
    # missing TVDB id that Sonarr requires). Empty means add is not blocked.
    add_blocked_reason: str = ""
    # Carried on every card so the Youth rating gate can judge it; "" fails closed.
    content_rating: str = ""
    recommendation_reason: str = ""
    facet_matches: List[str] = Field(default_factory=list)
    runtime_minutes: Optional[int] = None
    user_stars: Optional[int] = None
    view_count: int = 0
    view_offset_ms: Optional[int] = None
    duration_ms: Optional[int] = None
    total_episode_count: Optional[int] = None
    unwatched_episode_count: Optional[int] = None
    card_kind: Optional[str] = None
    locked: bool = False
    youth_ask: bool = False
    above_limit_label: str = ""


class CreditPerson(BaseModel):
    name: str
    tmdb_person_id: Optional[int] = None
    person_id: Optional[int] = None
    department: str = ""
    job: str = ""
    character: str = ""
    profile_url: str = ""
    billing_order: int = 0


class PlotKnowledge(BaseModel):
    """Per-title curator knowledge depth for title-detail UI (Phase D)."""

    has_overview: bool = False
    has_tagline: bool = False
    has_logline: bool = False
    has_synopsis: bool = False
    synopsis_supported: bool = False
    motifs: List[str] = Field(default_factory=list)
    themes: List[str] = Field(default_factory=list)
    neighbor_count: int = 0


class TitleDetail(TitleCard):
    cast: List[str] = Field(default_factory=list)
    directors: List[str] = Field(default_factory=list)
    keywords: List[str] = Field(default_factory=list)
    credits: List[CreditPerson] = Field(default_factory=list)
    file_size_bytes: int = 0
    last_viewed_at: Optional[int] = None
    arr_id: Optional[int] = None
    # Stable SQLite library_items.id for season/episode APIs (not the URL TMDB id).
    library_item_id: Optional[int] = None
    purge_score: Optional[float] = None
    purge_reason: str = ""
    trailer_youtube_key: str = ""
    plex_watch_url: str = ""
    plex_machine_id: str = ""
    release_date: str = ""
    first_air_date: str = ""
    collection_name: str = ""
    content_rating: str = ""
    original_language: str = ""
    countries: List[str] = Field(default_factory=list)
    status: str = ""
    plot_knowledge: Optional[PlotKnowledge] = None
    curator: Optional[Dict[str, Any]] = None
    reason: Optional[Dict[str, Any]] = None
    resume: Optional[Dict[str, Any]] = None
    on_list: bool = False
    watchlist_pin_id: Optional[str] = None
    playability: Optional[Dict[str, Any]] = None
    # Room-light colour from the cached backdrop. Null until that colour is stored.
    accent: Optional[str] = None


class ChatMessageBlock(BaseModel):
    type: Literal["text", "title_cards", "action_prompt", "suggested_replies"]
    content: str = ""
    items: List[TitleCard] = Field(default_factory=list)
    action: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant", "system"]
    blocks: List[ChatMessageBlock] = Field(default_factory=list)
    created_at: float = 0
    lens_id: Optional[str] = None


ChatContextType = Literal["title", "person", "channel", "episode", "page"]


class ChatContextPayload(BaseModel):
    """Optional page/item context passed when asking the curator from a surface."""

    type: ChatContextType
    id: str = Field(..., min_length=1, max_length=200)
    title: Optional[str] = Field(default=None, max_length=200)
    position_s: Optional[int] = Field(default=None, ge=0, le=604800)

    @field_validator("id")
    @classmethod
    def _clean_id(cls, value: str) -> str:
        cleaned = str(value).strip()
        if not cleaned:
            raise ValueError("context.id must not be blank")
        return cleaned

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = " ".join(str(value).split())
        return cleaned or None


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    session_id: Optional[str] = None
    lens_id: Optional[str] = None
    persona_id: Optional[str] = None
    context: Optional[ChatContextPayload] = None


class ActionConfirmRequest(BaseModel):
    token: str
    confirmed: bool = True


class PreferenceSignal(BaseModel):
    signal_type: Literal["explicit", "positive", "negative", "add", "dismiss"]
    text: str = ""
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: Optional[MediaType] = None
    lens_id: Optional[str] = None
    cluster_tag: Optional[str] = None
    weight: Optional[float] = None
    explicit_lock: Optional[bool] = None


class ViewportPayload(BaseModel):
    title: str = ""
    items: List[TitleCard] = Field(default_factory=list)


class Lens(BaseModel):
    lens_id: str
    lens_name: str
    description: str = ""
    created_at: Optional[str] = None


class LensCreate(BaseModel):
    lens_id: str = Field(..., min_length=1)
    lens_name: str = Field(..., min_length=1)
    description: str = ""


class LensUpdate(BaseModel):
    lens_name: Optional[str] = None
    description: Optional[str] = None


class ActiveLensPayload(BaseModel):
    lens_id: str


class PersonaPresetSummary(BaseModel):
    id: str
    name: str
    description: str
    tagline: str = ""
    nickname: Optional[str] = None
    val_bro_prof: float
    val_dipl_snark: float
    val_pass_auto: float
    identity_blurb: str = ""
    behavioral_anchor: str = ""
    typing_phrases: List[str] = Field(default_factory=list)
    composer_placeholders: List[str] = Field(default_factory=list)
    welcome_greeting: str = ""
    welcome_starters: List[str] = Field(default_factory=list)
    review_prompt_templates: Dict[str, str] = Field(default_factory=dict)
    accent_hue: str = ""


class PersonaUiCopy(BaseModel):
    typing_phrases: List[str] = Field(default_factory=list)
    composer_placeholders: List[str] = Field(default_factory=list)
    welcome_greeting: str = ""
    welcome_starters: List[str] = Field(default_factory=list)
    review_prompt_templates: Dict[str, str] = Field(default_factory=dict)
    accent_hue: str = ""
    job_status_phrases: List[str] = Field(default_factory=list)
    preset_tagline: str = ""
    preset_name: str = ""


class PersonaMetrics(BaseModel):
    metric_id: str = "current_profile"
    curator_name: str = "Curator"
    persona_identity: str = ""
    val_bro_prof: float = Field(default=0.5, ge=0.0, le=1.0)
    val_dipl_snark: float = Field(default=0.5, ge=0.0, le=1.0)
    val_pass_auto: float = Field(default=0.5, ge=0.0, le=1.0)
    persona_preset_id: Optional[str] = None
    persona_prompt_override: Optional[str] = None
    persona_mode: str = "sliders"
    behavioral_prompt: str = ""
    assembled_prompt: str = ""
    persona_ui: Optional["PersonaUiCopy"] = None
    last_modified: Optional[str] = None


class PersonaMetricsUpdate(BaseModel):
    curator_name: Optional[str] = None
    persona_identity: Optional[str] = None
    val_bro_prof: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_dipl_snark: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_pass_auto: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    persona_preset_id: Optional[str] = None
    persona_prompt_override: Optional[str] = None
    clear_persona_override: bool = False
    apply_preset: Optional[str] = None


class PersonaPreviewResponse(BaseModel):
    persona_mode: str
    behavioral_prompt: str
    assembled_prompt: str


class SystemConfigEntry(BaseModel):
    config_key: str
    config_value: str


class SystemConfigUpdate(BaseModel):
    values: Dict[str, str] = Field(default_factory=dict)


class MessageFeedbackRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    feedback: Optional[Literal["helpful", "not_helpful"]] = None
    # Why it was not helpful; ignored with "helpful".
    reason: Optional[Literal["wrong_facts", "not_for_me", "missed_the_ask"]] = None


class LensTasteEntry(BaseModel):
    lens_id: str
    cluster_tag: str
    weight: float = 1.0
    explicit_lock: bool = False
    last_updated: Optional[str] = None


class UserReviewCreate(BaseModel):
    rating_key: Optional[str] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str = Field(..., min_length=1)
    stars: float = Field(..., ge=0.5, le=5)
    review_text: str = ""
    review_tags: List[str] = Field(default_factory=list)
    prompted_by: str = "user"
    session_id: Optional[str] = None
    lens_id: Optional[str] = None
    prompt_id: Optional[str] = None
    replace_plex_rating: bool = False

    @field_validator("stars")
    @classmethod
    def _normalize_half_stars(cls, value: float) -> float:
        return normalize_stars(value)


class UserReview(BaseModel):
    id: str
    rating_key: Optional[str] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str
    stars: float
    review_text: str = ""
    review_tags: List[str] = Field(default_factory=list)
    prompted_by: str = "user"
    session_id: Optional[str] = None
    lens_id: Optional[str] = None
    plex_rating_synced: bool = False
    plex_synced_at: Optional[float] = None
    created_at: float
    updated_at: float

    @field_validator("stars")
    @classmethod
    def _normalize_half_stars(cls, value: float) -> float:
        return normalize_stars(value)


class RatingPrompt(BaseModel):
    id: str
    rating_key: str
    media_type: MediaType
    title: str
    completion_pct: float
    detected_at: float
    prompted_at: Optional[float] = None
    dismissed_at: Optional[float] = None
    review_id: Optional[str] = None
    user_id: Optional[str] = None


class WatchlistPin(BaseModel):
    id: str
    user_id: Optional[str] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str
    created_at: float
    plex_rating_key: Optional[str] = None
    # Enrichment (populated when the list is requested with ?enrich=1)
    poster_url: Optional[str] = None
    year: Optional[int] = None
    rating_key: Optional[str] = None
    in_library: Optional[bool] = None
    watched: Optional[bool] = None
    view_count: Optional[int] = None


class WatchlistCreate(BaseModel):
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str = Field(..., min_length=1)


class WatchlistListResponse(BaseModel):
    items: List[WatchlistPin] = Field(default_factory=list)
    count: int = 0


class WatchlistSyncSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    pull_on_login: Optional[bool] = None
    push_on_pin: Optional[bool] = None


class WatchlistSyncRequest(BaseModel):
    direction: str = "both"


class CuratedListOwner(BaseModel):
    id: Optional[str] = None
    name: str


class CuratedListShare(BaseModel):
    member_id: str
    name: str
    can_edit: bool = False


class CuratedListShareRequest(BaseModel):
    member_id: str = Field(..., min_length=1)
    can_edit: bool = False


class CuratedListReorderRequest(BaseModel):
    item_ids: List[str] = Field(default_factory=list)


class CuratedListItem(BaseModel):
    id: str
    list_id: str
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str
    library_item_id: Optional[int] = None
    position: int = 0
    note: str = ""
    # Course module this title belongs to ("" = no module).
    group_title: str = ""
    group_subtitle: str = ""
    added_by_user_id: Optional[str] = None
    added_by_name: Optional[str] = None
    year: Optional[int] = None
    runtime_min: Optional[int] = None
    duration_ms: Optional[int] = None
    poster_url: Optional[str] = None
    rating_key: Optional[str] = None
    in_library: bool = False
    content_rating: Optional[str] = None
    # The requesting member's own progress (courses): watched / in_progress / unwatched.
    watch_state: Optional[str] = None
    view_offset_ms: Optional[int] = None
    created_at: float


class CuratedList(BaseModel):
    id: str
    user_id: Optional[str] = None
    name: str
    description: str = ""
    list_kind: Literal["list", "playlist", "course"] = "list"
    visibility: Literal["private", "published"] = "private"
    published_at: Optional[float] = None
    created_at: float
    updated_at: float
    item_count: int = 0
    # Courses: the requesting member's progress (None for other kinds).
    watched_count: Optional[int] = None
    in_progress_count: Optional[int] = None
    next_item_id: Optional[str] = None
    owner: Optional[CuratedListOwner] = None
    shared_with: List[CuratedListShare] = Field(default_factory=list)
    source: Literal["mine", "shared", "curator"] = "mine"
    curator_name: str = ""
    copied_from_list_id: Optional[str] = None
    can_edit: bool = True
    is_owner: bool = True
    total_runtime_ms: int = 0
    total_runtime_min: int = 0
    preview_posters: List[str] = Field(default_factory=list)
    items: Optional[List[CuratedListItem]] = None


class CuratedListCreate(BaseModel):
    name: str = Field(..., min_length=1)
    description: str = ""
    list_kind: Literal["list", "playlist", "course"] = "list"
    curator_name: Optional[str] = None


class CuratedListUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1)
    description: Optional[str] = None
    list_kind: Optional[Literal["list", "playlist", "course"]] = None
    visibility: Optional[Literal["private", "published"]] = None


class CuratedListItemCreate(BaseModel):
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str = Field(..., min_length=1)
    library_item_id: Optional[int] = None
    note: str = Field(default="", max_length=2000)


class CuratedListItemUpdate(BaseModel):
    note: Optional[str] = Field(default=None, max_length=4000)
    position: Optional[int] = Field(default=None, ge=0, le=10000)
    group_title: Optional[str] = Field(default=None, max_length=200)
    group_subtitle: Optional[str] = Field(default=None, max_length=300)


class CuratedListCollectionResponse(BaseModel):
    items: List[CuratedList] = Field(default_factory=list)
    count: int = 0


class MediaIssueCreate(BaseModel):
    rating_key: Optional[str] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str = Field(..., min_length=1)
    code: Literal[
        "wrong_language", "bad_video", "bad_audio", "wrong_title",
        "mismatch", "missing_subs", "duplicate", "other",
    ]
    note: str = Field(default="", max_length=2000)


class MediaIssueUpdate(BaseModel):
    status: Literal["open", "approved", "repairing", "resolved", "rejected"]


class MediaIssue(BaseModel):
    id: str
    reporter_user_id: Optional[str] = None
    rating_key: Optional[str] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    media_type: MediaType
    title: str
    code: str
    note: str = ""
    status: str
    repair_action: str = ""
    repair_log: List[Dict[str, Any]] = Field(default_factory=list)
    created_at: float
    updated_at: float
    resolved_at: Optional[float] = None


class TasteClusterUpdate(BaseModel):
    cluster_tag: str = Field(min_length=1, max_length=80)
    weight: float = Field(ge=0.0, le=1.0)
    explicit_lock: Optional[bool] = False


class TasteClusterPatch(BaseModel):
    clusters: List[TasteClusterUpdate] = Field(default_factory=list, max_length=40)


class CourseProgressUpdate(BaseModel):
    position: int = Field(ge=0, default=0)
    completed: bool = False


# --- Persona Templates (per-conversation persona selection) ---


class PersonaTemplate(BaseModel):
    """A reusable persona configuration with 7 behavioral sliders.

    Personas come in three visibility tiers:
    - ``builtin``: shipped with CuratorX, immutable (Classic Curator, etc.)
    - ``shared``: created by the server owner, visible to all users
    - ``private``: created by an individual user, visible only to them
    """

    id: str
    name: str
    nickname: Optional[str] = None
    visibility: str
    owner_user_id: Optional[str] = None
    val_bro_prof: float = Field(default=0.5, ge=0.0, le=1.0)
    val_dipl_snark: float = Field(default=0.5, ge=0.0, le=1.0)
    val_pass_auto: float = Field(default=0.5, ge=0.0, le=1.0)
    val_depth: float = Field(default=0.5, ge=0.0, le=1.0)
    val_obscurity: float = Field(default=0.5, ge=0.0, le=1.0)
    val_verbosity: float = Field(default=0.5, ge=0.0, le=1.0)
    val_formality: float = Field(default=0.5, ge=0.0, le=1.0)
    system_prompt_override: Optional[str] = None
    accent_color: Optional[str] = None
    is_default: bool = False
    created_at: Optional[str] = None


class PersonaTemplateCreate(BaseModel):
    """Payload for creating a new persona template (all 7 sliders validated)."""

    name: str = Field(..., min_length=1, max_length=100)
    val_bro_prof: float = Field(default=0.5, ge=0.0, le=1.0)
    val_dipl_snark: float = Field(default=0.5, ge=0.0, le=1.0)
    val_pass_auto: float = Field(default=0.5, ge=0.0, le=1.0)
    val_depth: float = Field(default=0.5, ge=0.0, le=1.0)
    val_obscurity: float = Field(default=0.5, ge=0.0, le=1.0)
    val_verbosity: float = Field(default=0.5, ge=0.0, le=1.0)
    val_formality: float = Field(default=0.5, ge=0.0, le=1.0)
    system_prompt_override: Optional[str] = None
    accent_color: Optional[str] = None


class PersonaTemplateUpdate(BaseModel):
    """Payload for updating a persona template (all fields optional)."""

    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    val_bro_prof: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_dipl_snark: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_pass_auto: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_depth: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_obscurity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_verbosity: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    val_formality: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    system_prompt_override: Optional[str] = None
    accent_color: Optional[str] = None


class SeasonEpisodeItem(BaseModel):
    """Single episode entry returned by TV season/episode library routes."""

    id: Optional[int] = None
    show_title: str = ""
    rating_key: Optional[str] = None
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    title: str = ""
    runtime_minutes: Optional[int] = None
    view_count: int = 0
    unwatched: bool = True
    file_size: int = 0
    aired_at: Optional[str] = None
    air_date: Optional[str] = None


class ShowSeasonItem(BaseModel):
    """Season bucket returned by ``GET /api/library/tv/seasons``."""

    season_number: Optional[int] = None
    episode_count: int = 0
    watched_count: int = 0
    file_size_bytes: int = 0
    air_date_first: Optional[str] = None
    air_date_last: Optional[str] = None
    episodes: List[SeasonEpisodeItem] = Field(default_factory=list)


class ShowSeasonsResponse(BaseModel):
    """Response payload for ``GET /api/library/tv/seasons``."""

    show_id: Optional[int] = None
    show_title: str = ""
    rating_key: Optional[str] = None
    tmdb_id: Optional[int] = None
    tvdb_id: Optional[int] = None
    total_seasons: int = 0
    total_episodes: int = 0
    file_size_bytes: int = 0
    truncated: bool = False
    seasons: List[ShowSeasonItem] = Field(default_factory=list)
