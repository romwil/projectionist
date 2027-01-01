"""LLM tool schemas (``TOOL_DEFINITIONS``) and feature-gated selection.

Behavior-preserving extraction from the former single-file
``projectionist.agent.tools`` module. The schema list and its wording are verbatim
(M2's prompt-injection additions included); ``build_tool_definitions`` and the
tool-name sets are re-exported from the package so existing imports resolve.
"""

from __future__ import annotations

from typing import Any, List, Mapping, Optional

from projectionist import authz
from projectionist.config_store import Settings


_LIBRARY_FILTER = {
    "type": "object",
    "description": (
        "Fill the list with EVERY owned title matching these filters (same names as query_library; no page "
        "limit). Use this instead of copying items by hand whenever the list is 'all my ...', a genre, an "
        "era or more than about 20 titles. The result's items_added is the true count."
    ),
    "properties": {
        "media_type": {"type": "string", "enum": ["movie", "show"]},
        "year_from": {"type": "integer"},
        "year_to": {"type": "integer"},
        "genres": {"type": "string", "description": "Comma-separated genre names"},
        "directors": {"type": "string"},
        "cast": {"type": "string"},
        "keywords": {"type": "string", "description": "Comma-separated theme keywords"},
        "countries": {"type": "string"},
        "content_ratings": {"type": "string"},
        "original_language": {"type": "string"},
        "collection_name": {"type": "string"},
        "query": {"type": "string", "description": "Words in the title or summary"},
        "runtime_max": {"type": "integer"},
        "vote_min": {"type": "number"},
        "recently_added_days": {"type": "integer"},
        "unwatched_only": {"type": "boolean"},
        "sort": {"type": "string", "enum": ["title", "year", "vote_average", "added_at", "runtime_minutes"]},
    },
}

TOOL_DEFINITIONS: List[Mapping[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_library",
            "description": (
                "Search the user's Plex library by theme, genre, title, or mood. "
                "Uses semantic/fuzzy matching over owned titles — not for exact external lookups. "
                "For a named title, pass the bare title (optionally media_type). Response includes "
                "presence (exact|partial|none) and exact_title_matches — use those before claiming "
                "a title is missing or offering Radarr/Sonarr/Seerr. Empty/partial is uncertain, not absence."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "research_title",
            "description": (
                "Research a specific movie or show from public sources: Wikidata facts "
                "(credits, keywords, images), Wikipedia, optional OMDb, and optional TVDB. Use this "
                "when a local record or search result has thin plot/credit data. Returns provenance and "
                "honest source gaps; it is not arbitrary web browsing."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer", "description": "Optional local library item id"},
                    "title": {"type": "string"},
                    "year": {"type": "integer"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "imdb_id": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_about_film",
            "description": (
                "Read what has been written about a film or series: why it matters, its themes, music, camera work, "
                "how it was made, how it was received, what it influenced. Returns whole passages with their source. "
                "Use it before explaining or teaching anything about a title; the source is shown under your answer."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer", "description": "Local library item id, when we own it"},
                    "title": {"type": "string"},
                    "year": {"type": "integer"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "about": {
                        "type": "string",
                        "enum": [
                            "why_it_matters", "themes", "music", "camera", "making", "reception", "influence",
                        ],
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_about_subject",
            "description": (
                "Read about a subject in film: a technique (leitmotif, long take), a movement, a genre, a period, a "
                "filmmaker's way of working. Returns passages with their source. Pass only the subject's name."
            ),
            "parameters": {
                "type": "object",
                "properties": {"subject": {"type": "string", "description": "e.g. French New Wave"}},
                "required": ["subject"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "research_person",
            "description": "Research a filmmaker or performer from Wikidata and Wikipedia and return public biography plus filmography with provenance.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "tmdb_id": {"type": "integer"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "research_company",
            "description": "Research a production company from Wikidata and Wikipedia, by name.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}, "tmdb_id": {"type": "integer"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_filmographies",
            "description": "Compare two people’s filmographies by counts and shared credits; do not infer subjective similarity.",
            "parameters": {
                "type": "object",
                "properties": {
                    "left_name": {"type": "string"},
                    "left_tmdb_id": {"type": "integer"},
                    "right_name": {"type": "string"},
                    "right_tmdb_id": {"type": "integer"},
                },
                "required": ["left_name", "right_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall_repo_memory",
            "description": (
                "Recall what Projectionist already knows about a title, person, or company from its "
                "persistent, source-cited repository memory: the latest research snapshot, when it "
                "was first known and last refreshed, saved insights, and how often it has come up. "
                "Call this BEFORE declaring you have no information — the store may already hold a "
                "cited answer. Returns provenance for prose citations; never local file paths."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Entity name (title, person, or company)"},
                    "entity_type": {"type": "string", "enum": ["title", "person", "company", "location", "other"]},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_memory",
            "description": (
                "Fuzzy-search the persistent repository knowledge store — \"what do I already know "
                "about X\". Returns matching entities with type and freshness so you can then "
                "recall_repo_memory the best match. Use before research when the user references "
                "something you may have already looked up."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_repo_insight",
            "description": (
                "Persist a durable, source-cited insight about a known repository entity (a lasting "
                "fact or synthesis worth remembering across sessions — Scholar cited knowledge). "
                "Cite sources so the claim can be repeated with provenance. The entity must already "
                "exist in memory (research it first if needed). Use for shared/library knowledge — "
                "NOT for private user facts (use remember_about_user for those)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Entity name; resolved against known entities"},
                    "entity_id": {"type": "string", "description": "Exact entity id from recall_repo_memory/search_memory"},
                    "entity_type": {"type": "string", "enum": ["title", "person", "company", "location", "other"]},
                    "insight": {"type": "string"},
                    "citations": {
                        "type": "array",
                        "description": "Sources backing the insight",
                        "items": {
                            "type": "object",
                            "properties": {
                                "source": {"type": "string", "description": "e.g. Wikidata, Wikipedia"},
                                "ref": {"type": "string", "description": "Optional reference/URL"},
                                "note": {"type": "string"},
                            },
                        },
                    },
                },
                "required": ["insight"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_similar_titles",
            "description": (
                "Find titles similar or surprisingly adjacent to a seed library title using "
                "cached named plot links (explainable neighbors only — never cosine-only peers). "
                "Each item.explanation.sentence is the card why. Empty items mean the Named "
                "kinship cache is not ready, not that nothing is related. Prefer this over "
                "search_library when the user asks for 'more like X' or 'something similar but unexpected'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {
                        "type": "integer",
                        "description": "Library item id of the seed title",
                    },
                    "title": {
                        "type": "string",
                        "description": "Seed title to look up when item_id is unknown",
                    },
                    "year": {
                        "type": "integer",
                        "description": "Release/air year to disambiguate same-name seed titles",
                    },
                    "media_type": {
                        "type": "string",
                        "enum": ["movie", "show"],
                        "description": "Optional media type to disambiguate same-name seed titles",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["similar", "surprising"],
                        "description": "similar = high cosine; surprising = high cosine with low genre/keyword/credit overlap",
                    },
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_for_you",
            "description": (
                "Return Explore For you: unwatched titles with a named watched_bridge explanation, "
                "or an honest empty note. Use this when the user asks why For you is empty or "
                "what For you is recommending — quote items[].explanation.sentence or the note. "
                "Never fill with cosine-similar browse hits."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_collection_gaps",
            "description": (
                "Find movies or shows missing from the library for a genre/decade/theme query. "
                "For recent history miniseries (not science-focused) prefer media_type=show, "
                "genres=History, tv_type=miniseries, without_genres='Science Fiction', year_from "
                "(e.g. 2018) — do NOT put the whole user sentence in query (search ignores "
                "tv_type and yields mismatched titles/IDs). For branded asks (BBC science docs) "
                "pass query and/or companies plus genres=Documentary. Never invent titles or "
                "numeric ids when filters fail; trust returned item tmdb_id/tvdb_id only."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "genres": {
                        "type": "string",
                        "description": (
                            "Comma-separated genre names (e.g. Documentary, Drama). "
                            "Aliases like Science→Science Fiction are accepted; ambiguous names "
                            "return genres_candidates to clarify."
                        ),
                    },
                    "without_genres": {
                        "type": "string",
                        "description": (
                            "Comma-separated genres to exclude "
                            "(e.g. Science Fiction for 'not science-focused')"
                        ),
                    },
                    "keywords": {
                        "type": "string",
                        "description": "Theme keywords resolved to known subjects (OR'd when several match)",
                    },
                    "without_keywords": {
                        "type": "string",
                        "description": "Comma-separated theme keywords to exclude from discover/search",
                    },
                    "companies": {
                        "type": "string",
                        "description": "Comma-separated production companies / brands (e.g. BBC)",
                    },
                    "tv_type": {
                        "type": "string",
                        "enum": ["miniseries", "scripted", "documentary", "reality", "news", "talk"],
                        "description": "TV show type filter (shows only); use miniseries for limited series",
                    },
                    "query": {
                        "type": "string",
                        "description": (
                            "Free-text search for themed gaps "
                            "(e.g. 'BBC science anthropology documentary'). "
                            "year_from/year_to also apply on this path."
                        ),
                    },
                },
                "required": ["media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_hidden_gems",
            "description": "Recommend highly rated titles not in the library, filtered by taste.",
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "query": {"type": "string"},
                },
                "required": ["media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_purge_candidates",
            "description": "Find library items wasting drive space that are unlikely to be watched.",
            "parameters": {"type": "object", "properties": {"limit": {"type": "integer"}}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_preference",
            "description": "Store an explicit user taste preference for future recommendations.",
            "parameters": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_about_user",
            "description": (
                "Remember a user-provided private fact, goal, intention, callback/in-joke, "
                "or external watch for that same user only. Use kind=callback only when the "
                "user consents to remembering an in-joke or shared reference. For callbacks "
                "tied to a library title, pass title identity fields so dig-in / Chat about "
                "this deep-links can surface later."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": [
                            "self_disclosure",
                            "learning_goal",
                            "watch_intention",
                            "watched_external",
                            "follow_up",
                            "preference",
                            "callback",
                        ],
                    },
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "rating_key": {"type": "string"},
                    "year": {"type": "integer"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall_user_memory",
            "description": "Recall only the current user's private memory. Never use it for another account.",
            "parameters": {"type": "object", "properties": {"limit": {"type": "integer"}}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_radarr",
            "description": (
                "Propose adding a movie to Radarr. Returns a confirmation_token. "
                "The user confirms it with the Confirm button in the app. "
                "For titles already in the Plex library but missing from Radarr "
                "(in_library / Owned not in Radarr), set search_for_movie=false to register "
                "the existing file without starting a download search. True gaps (not on disk) "
                "should keep search_for_movie=true (default)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "tmdb_id": {"type": "integer"},
                    "title": {"type": "string"},
                    "search_for_movie": {
                        "type": "boolean",
                        "description": (
                            "When false, register an on-disk title in Radarr without searching "
                            "for a download. Defaults to false automatically when the title is "
                            "already in the library and not in Radarr."
                        ),
                    },
                },
                "required": ["tmdb_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_sonarr",
            "description": (
                "Propose adding a TV show to Sonarr. Returns a confirmation_token. "
                "The user confirms it with the Confirm button in the app."
            ),
            "parameters": {
                "type": "object",
                "properties": {"tvdb_id": {"type": "integer"}, "title": {"type": "string"}},
                "required": ["tvdb_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_via_seerr",
            "description": (
                "Queue a movie or TV show request in Seerr for household members. "
                "Always returns a confirmation_token; nothing is submitted until the user "
                "presses Confirm in the app."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "title": {"type": "string"},
                },
                "required": ["media_type", "tmdb_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_acquire_path",
            "description": (
                "Build an explicit consented find→availability→request path for a title "
                "(library check, then Seerr request with confirmation token). Prefer this "
                "when walking a member through acquisition step by step."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "title": {"type": "string"},
                },
                "required": ["title", "media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "approve_seerr_request",
            "description": "Approve a pending Seerr media request by request id (owner only).",
            "parameters": {
                "type": "object",
                "properties": {"request_id": {"type": "integer"}},
                "required": ["request_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_seerr_movie",
            "description": "Search Seerr/Overseerr for movies to request (requires Seerr enabled).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Movie title to search"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_seerr_tv",
            "description": "Search Seerr/Overseerr for TV shows to request (requires Seerr enabled).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "TV show title to search"},
                    "limit": {"type": "integer"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_from_arr",
            "description": (
                "Propose removing a title from Radarr/Sonarr. Returns a confirmation_token. "
                "The user confirms it with the Confirm button in the app. "
                "Prefer tmdb_id for movies and tvdb_id for shows so the correct Radarr/Sonarr id is resolved. "
                "Use when the owner does not want the title again (adds import exclusion when confirmed). "
                "Do NOT use for corrupted or wrong files — use mark_bad_media instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "arr_id": {"type": "integer", "description": "Radarr/Sonarr internal id (optional if tmdb_id/tvdb_id provided)"},
                    "tmdb_id": {"type": "integer", "description": "TMDB id for movies"},
                    "tvdb_id": {"type": "integer", "description": "TVDB id for shows"},
                    "title": {"type": "string"},
                    "delete_files": {"type": "boolean"},
                },
                "required": ["media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mark_bad_media",
            "description": (
                "Propose asking Radarr/Sonarr to delete a corrupted or wrong on-disk file and search for a "
                "replacement (owner only; the owner confirms in the app). Does NOT add import or acquisition exclusions — the title stays wanted. "
                "Use for bad video/audio/wrong download/platform replace. Do NOT use when the owner "
                "wants the title gone forever (use remove_from_arr or full library delete instead). "
                "Prefer rating_key from library tools; otherwise tmdb_id (movies) or tvdb_id (shows). "
                "For a single bad TV episode, pass episode_rating_key or season_number+episode_number."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "rating_key": {"type": "string", "description": "Plex/library rating key when known"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer", "description": "TMDB id for movies"},
                    "tvdb_id": {"type": "integer", "description": "TVDB id for shows"},
                    "episode_rating_key": {"type": "string", "description": "Episode rating key for one bad TV episode"},
                    "season_number": {"type": "integer"},
                    "episode_number": {"type": "integer"},
                    "note": {"type": "string", "description": "Optional owner note (corruption, wrong file, etc.)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_beyond_library",
            "description": (
                "Resolve an external movie/show before add_to_radarr/add_to_sonarr. "
                "Prefer tmdb_id when known (exact one title card). Otherwise pass title+year "
                "so same-name hits are not expanded into multiple turnstyle cards. "
                "Title-only search may return several candidates for disambiguation. "
                "Pass reason with a specific curator rationale for why this title fits "
                "(taste/context — never pipeline labels like 'title match')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Title to look up (required unless tmdb_id is set)",
                    },
                    "tmdb_id": {
                        "type": "integer",
                        "description": (
                            "Exact TMDB id when already known — returns that single work only "
                            "(preferred over title search for recommendations)."
                        ),
                    },
                    "year": {
                        "type": "integer",
                        "description": (
                            "Release/air year — when set, only that year is returned as cards "
                            "(does not expand to other years with the same title)."
                        ),
                    },
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "limit": {"type": "integer", "description": "Max results to return (default 10)"},
                    "reason": {
                        "type": "string",
                        "description": (
                            "Optional curator rationale shown on the title card Why this? — "
                            "specific to taste/context, not an internal search source label."
                        ),
                    },
                },
                "required": ["media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_recommendation_reasons",
            "description": (
                "Attach curator rationale to title cards already returned this turn. "
                "Use after search_beyond_library / gap tools so Why this? shows taste-based reasons, "
                "not pipeline labels. One short sentence per title."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "reasons": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tmdb_id": {"type": "integer"},
                                "reason": {"type": "string"},
                            },
                            "required": ["tmdb_id", "reason"],
                        },
                        "description": "List of {tmdb_id, reason} pairs for cards already attached",
                    },
                },
                "required": ["reasons"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_title_detail",
            "description": "Get rich metadata for a specific title by tmdb_id, tvdb_id or rating_key.",
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "rating_key": {"type": "string"},
                },
                "required": ["media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explore_genre",
            "description": (
                "Browse a genre: owned titles (include_missing=false) or missing titles to add "
                "(include_missing=true). Do not use for add recommendations when the user only "
                "wants missing titles — prefer find_collection_gaps or recommend_hidden_gems. "
                "For TV gaps, optional tv_type (miniseries/scripted) and without_genres apply."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "genre": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "include_missing": {
                        "type": "boolean",
                        "description": "When true, include titles not in library (add candidates)",
                    },
                    "tv_type": {
                        "type": "string",
                        "enum": ["miniseries", "scripted", "documentary", "reality", "news", "talk"],
                        "description": "TV show type for missing discover (shows only)",
                    },
                    "without_genres": {
                        "type": "string",
                        "description": "Comma-separated genres to exclude from missing discover",
                    },
                },
                "required": ["genre", "media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "what_to_watch_tonight",
            "description": (
                "Tonight's For you picks: named watched_bridge links to something "
                "the house finished, plus a continue list of in-progress TV. "
                "Empty means no named link to something finished yet. Optional "
                "runtime_max / media_type filter that list; they do not invent substitutes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "limit": {"type": "integer"},
                    "runtime_max": {
                        "type": "integer",
                        "description": "Keep only bridge picks at or under this runtime (minutes).",
                    },
                    "mood": {
                        "type": "string",
                        "description": "Ignored — mood is not a parallel tonight ranker.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_library",
            "description": (
                "Browse titles the user already owns with rich filters. "
                "Supports year/decade, genre, director, cast, keywords, runtime, ratings, "
                "date added (added_from, added_to, recently_added_days, sort=added_at), "
                "watch state (last_viewed_from/to, stale_days, Plex completion-count view_count), file_size for purge, "
                "Radarr/Sonarr presence (in_radarr, in_sonarr), "
                "semantic_query, fts_query, and TV progress fields. Returns total_matched and has_more."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "genres": {"type": "string", "description": "Comma-separated genre names"},
                    "directors": {"type": "string", "description": "Comma-separated director names"},
                    "cast": {"type": "string", "description": "Comma-separated actor names"},
                    "keywords": {"type": "string", "description": "Comma-separated theme keywords"},
                    "countries": {"type": "string", "description": "Comma-separated countries"},
                    "content_ratings": {"type": "string", "description": "Comma-separated content ratings"},
                    "original_language": {"type": "string"},
                    "query": {"type": "string", "description": "Keyword filter on title/summary"},
                    "fts_query": {"type": "string", "description": "Full-text search across metadata"},
                    "semantic_query": {"type": "string", "description": "Mood/theme semantic search"},
                    "unwatched_only": {"type": "boolean"},
                    "min_view_count": {
                        "type": "integer",
                        "description": (
                            "Minimum Plex completed/marked-played count for movies; "
                            "minimum completed episode-play sum for synced shows"
                        ),
                    },
                    "max_view_count": {
                        "type": "integer",
                        "description": (
                            "Maximum Plex completed/marked-played count (0 = never completed); "
                            "not a playback-session count"
                        ),
                    },
                    "stale_days": {
                        "type": "integer",
                        "description": "Not watched in this many days (includes never watched)",
                    },
                    "recently_added_days": {
                        "type": "integer",
                        "description": "Added to Plex within the last N days",
                    },
                    "added_from": {
                        "type": "string",
                        "description": "Added on/after date (YYYY-MM-DD or unix timestamp)",
                    },
                    "added_to": {
                        "type": "string",
                        "description": "Added on/before date (YYYY-MM-DD or unix timestamp)",
                    },
                    "last_viewed_from": {
                        "type": "string",
                        "description": "Last watched on/after date (YYYY-MM-DD or unix timestamp)",
                    },
                    "last_viewed_to": {
                        "type": "string",
                        "description": "Last watched on/before date (YYYY-MM-DD or unix timestamp)",
                    },
                    "runtime_min": {"type": "integer"},
                    "runtime_max": {"type": "integer"},
                    "vote_min": {"type": "number"},
                    "vote_max": {"type": "number"},
                    "file_size_min": {"type": "integer", "description": "Minimum file size in bytes"},
                    "file_size_max": {"type": "integer", "description": "Maximum file size in bytes"},
                    "in_radarr": {
                        "type": "boolean",
                        "description": "Filter by Radarr presence (false = in Plex but missing from Radarr)",
                    },
                    "in_sonarr": {
                        "type": "boolean",
                        "description": "Filter by Sonarr presence (false = in Plex but missing from Sonarr)",
                    },
                    "missing_tmdb_id": {
                        "type": "boolean",
                        "description": "Titles without TMDB id (metadata gaps)",
                    },
                    "in_progress_only": {"type": "boolean", "description": "Shows partially watched"},
                    "min_total_episodes": {
                        "type": "integer",
                        "description": "Minimum total_episode_count (TV shows)",
                    },
                    "max_total_episodes": {
                        "type": "integer",
                        "description": "Maximum total_episode_count (TV shows)",
                    },
                    "sort": {
                        "type": "string",
                        "enum": [
                            "title",
                            "year",
                            "view_count",
                            "file_size",
                            "vote_average",
                            "runtime_minutes",
                            "added_at",
                            "last_viewed_at",
                            "unwatched_episode_count",
                            "total_episode_count",
                        ],
                    },
                    "offset": {"type": "integer"},
                    "limit": {"type": "integer", "description": "Max 50 per page"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_library",
            "description": (
                "Aggregate owned library counts without listing every title. "
                "group_by: decade, year, genre, media_type, director, actor, keyword, "
                "country, language, content_rating, runtime_bucket, decade_genre."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "group_by": {
                        "type": "string",
                        "enum": [
                            "decade",
                            "year",
                            "genre",
                            "media_type",
                            "director",
                            "actor",
                            "keyword",
                            "country",
                            "language",
                            "content_rating",
                            "runtime_bucket",
                            "decade_genre",
                        ],
                    },
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "genres": {"type": "string", "description": "Comma-separated genre names"},
                },
                "required": ["group_by"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_library_overview",
            "description": "Get compact library inventory stats: totals, decades, genres, directors, TV progress.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_facet_catalog",
            "description": (
                "List top directors, actors, keywords, countries, languages, plot motifs, "
                "or themes in the owned library."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "facet_type": {
                        "type": "string",
                        "enum": [
                            "director",
                            "actor",
                            "keyword",
                            "country",
                            "language",
                            "motif",
                            "theme",
                        ],
                    },
                    "limit": {"type": "integer"},
                },
                "required": ["facet_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_relations",
            "description": (
                "List title_relations edges from a seed library item (collection, neighbor, "
                "shared_crew, or llm_theme). Prefer walk_relations for a shallow multi-hop walk."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer", "description": "Library item id"},
                    "title": {
                        "type": "string",
                        "description": "Seed title lookup when item_id is unknown",
                    },
                    "relation": {
                        "type": "string",
                        "enum": ["collection", "neighbor", "shared_crew", "llm_theme"],
                        "description": "Optional relation filter",
                    },
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "walk_relations",
            "description": (
                "Shallow BFS over title_relations from a seed (depth 1–2). Uses the idle "
                "title_relations_refresh cache — empty means the graph has not been built yet."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "integer"},
                    "title": {"type": "string"},
                    "relation": {
                        "type": "string",
                        "enum": ["collection", "neighbor", "shared_crew", "llm_theme"],
                    },
                    "depth": {"type": "integer"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "titles_by_person",
            "description": (
                "List in-library titles linked to a person via structured credits "
                "(person_id, or an older tmdb_person_id)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "person_id": {
                        "type": "integer",
                        "description": "Local people.id",
                    },
                    "tmdb_person_id": {
                        "type": "integer",
                        "description": "TMDB person id",
                    },
                    "name": {
                        "type": "string",
                        "description": "Person name lookup when ids are unknown",
                    },
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_tv_episodes",
            "description": "Browse unwatched or all episodes for a TV show the user owns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "show": {"type": "string", "description": "Show title"},
                    "show_id": {"type": "integer"},
                    "season": {"type": "integer"},
                    "unwatched_only": {"type": "boolean"},
                    "offset": {"type": "integer"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "summarize_tv_progress",
            "description": "Summarize TV completion progress by show or season.",
            "parameters": {
                "type": "object",
                "properties": {
                    "group_by": {"type": "string", "enum": ["show", "season"]},
                    "in_progress_only": {"type": "boolean"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_watch_patterns",
            "description": (
                "Summarize watch-state patterns: top genres, stale titles, movie completion "
                "counts, and TV episode-completion counts. Does not report playback sessions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_user_reviews",
            "description": "Query the user's personal title reviews by title, rating, or media type.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "rating_key": {"type": "string"},
                    "tmdb_id": {"type": "integer"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "min_stars": {"type": "integer"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_user_review",
            "description": (
                "Save or update a personal review for a watched title. "
                "Stars accept half-star values (0.5–5 in 0.5 steps, e.g. 4.5). Never ask the user to round."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "stars": {
                        "type": "number",
                        "minimum": 0.5,
                        "maximum": 5,
                        "description": "Star rating from 0.5 to 5 in 0.5 increments (half-stars allowed).",
                    },
                    "review_text": {"type": "string"},
                    "review_tags": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "rating_key": {"type": "string"},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "replace_plex_rating": {
                        "type": "boolean",
                        "description": "Overwrite an existing Plex star rating when it differs.",
                    },
                    "force_replace": {
                        "type": "boolean",
                        "description": "Alias for replace_plex_rating.",
                    },
                },
                "required": ["title", "media_type", "stars"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_titles_to_rate",
            "description": (
                "List ~10 recently viewed or near-complete titles without a personal review. "
                "Surfaces rateable cards in the UI — prefer this when the user asks to rate/review "
                "recently watched titles instead of multi-turn Q&A."
            ),
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_review_dialogue",
            "description": (
                "Optional persona-voiced multi-turn review dialogue for a single title. "
                "Prefer suggest_titles_to_rate for batch \"rate recently watched\" requests. "
                "Returns an opener from review_prompt_templates plus follow-up questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "rating_key": {"type": "string"},
                    "template_key": {
                        "type": "string",
                        "enum": ["near_complete", "rewatch", "family"],
                    },
                    "completion_pct": {"type": "number"},
                },
                "required": ["title", "media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_watchlist",
            "description": (
                "List titles the user pinned to their personal watchlist, "
                "including in_library / watched signals when matched."
            ),
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_watchlist",
            "description": (
                "Pin a title to the user's personal watchlist (and push to Plex Discover when sync is enabled). "
                "No confirmation token required."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                },
                "required": ["title", "media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_from_watchlist",
            "description": (
                "Remove a title from the user's personal watchlist by pin_id or tmdb/tvdb identity. "
                "No confirmation token required."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "pin_id": {"type": "string"},
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "curate_watchlist",
            "description": (
                "Suggest watchlist prune candidates (already watched) and note that adds should come from discovery tools. "
                "Does not silently delete pins."
            ),
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "critique_watchlist",
            "description": (
                "Persona-flavored commentary on the user's watchlist (roast stale pins, praise deep cuts). "
                "Read-only unless paired with explicit curate/remove actions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "focus_title": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_lists",
            "description": (
                "Every Projectionist list, collection and course this member can open: their "
                "own, ones shared with them, curator lists (including ones you made) and "
                "household collections. Not Plex collections. Returns id, name, list_kind, "
                "source (mine/shared/curator/household), can_edit and item_count. To see the "
                "titles on one, call get_list."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "list_kind": {
                        "type": "string",
                        "enum": ["list", "playlist", "course"],
                        "description": "Only this kind.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_list",
            "description": (
                "Open one Projectionist list, collection or course and return its titles "
                "(item_id, title, year, tmdb_id, in_library, note, module) plus, for courses, "
                "the member's own progress. Find it by list_id or name (partial names work). "
                "Use this before saying what is or isn't on a list."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "list_id": {"type": "string"},
                    "list_name": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_live_channel",
            "description": (
                "Create a Projectionist Live TV channel from a plain-text description of what the owner wants "
                "(e.g. 'late-night 70s kaiju & sci-fi double features' or 'cozy British baking shows'). "
                "Owner only. Set preview=true to inspect matched library titles before publishing, or "
                "preview=false (default) to create and schedule the channel in the Live Guide immediately."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "Plain-text description of the channel's theme, vibe, genres, decade, or titles",
                    },
                    "name": {
                        "type": "string",
                        "description": "Optional custom channel name (derived automatically if omitted)",
                    },
                    "channel_number": {
                        "type": "integer",
                        "description": "Optional channel number (auto-assigned if omitted or 0)",
                    },
                    "programming_mode": {
                        "type": "string",
                        "enum": ["shuffle", "sequential"],
                    },
                    "media_scope": {
                        "type": "string",
                        "enum": ["both", "movies", "tv"],
                    },
                    "preview": {
                        "type": "boolean",
                        "description": "True to preview matched titles without creating the channel yet",
                    },
                },
                "required": ["description"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_live_channel",
            "description": (
                "Draft a whole Live Studio channel from the owner's sentence: what it airs (lists, collections, "
                "shows, genres) and when (weekly blocks such as 'Saturday 8-11am cartoons' or 'Fridays 8pm a movie'). "
                "Owner only. Nothing is saved: the result links to Live Studio, where the owner previews the first "
                "day and accepts or tweaks it. Pass the owner's words as they said them, once. Every channel already "
                "runs 24/7, starts programmes on the quarter hour (:00, :15, :30, :45) and fills gaps with filler, "
                "so never ask for nights, time slots or block lengths: if none were given, it plays all day. If the "
                "titles are on a list, name that list. If it returns an error, tell the owner why; don't reword and retry."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sentence": {
                        "type": "string",
                        "description": "The owner's description of the channel, in their words",
                    },
                },
                "required": ["sentence"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_list",
            "description": (
                "Create a Projectionist list, collection, or course (the default for any "
                "'make me a collection/course' ask unless the user says Plex). "
                "Set publish=true to make it a household-visible collection (owner only); "
                "list_kind=course for a cinema course: give every course item a group_title "
                "(its module, in viewing order) and a note (Markdown study note). "
                "Pass items (title, media_type, tmdb_id "
                "for BOTH movies and TV shows — never put a tmdb_id in tvdb_id; optional "
                "library_item_id and tvdb_id) to fill it in the same call. Result reports "
                "items (with verified title_url and in_library) / items_added / items_failed / "
                "published. No confirmation token required. For a Plex-only shelf use "
                "create_plex_collection instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "list_kind": {
                        "type": "string",
                        "enum": ["list", "playlist", "course"],
                        "description": "course = cinema course; list/playlist otherwise (default list)",
                    },
                    "publish": {
                        "type": "boolean",
                        "description": "Publish to household Collections shelves (owner only; default false)",
                    },
                    "from_library": _LIBRARY_FILTER,
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "media_type": {"type": "string", "enum": ["movie", "show"]},
                                "tmdb_id": {
                                    "type": "integer",
                                    "description": "Primary canonical TMDB id for both movies and TV shows",
                                },
                                "tvdb_id": {
                                    "type": "integer",
                                    "description": "Optional TVDB id for TV shows only (never pass a TMDB id here)",
                                },
                                "note": {
                                    "type": "string",
                                    "description": "Course study note for this title (Markdown): why it matters, what to watch for",
                                },
                                "group_title": {
                                    "type": "string",
                                    "description": "Course module this title belongs to, e.g. 'Module 1: Origins' (courses)",
                                },
                                "group_subtitle": {
                                    "type": "string",
                                    "description": "One-line module subtitle (optional)",
                                },
                                "library_item_id": {"type": "integer"},
                            },
                            "required": ["title", "media_type"],
                        },
                    },
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_list",
            "description": (
                "Add a title to a named Projectionist curated list by list_id or list_name, or many at once "
                "with from_library (every owned title matching a filter; ones already there are skipped). "
                "One title requires title + media_type and prefers canonical tmdb_id (for both movies and shows). "
                "Never put a tmdb_id in tvdb_id. No confirmation token."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "list_id": {"type": "string"},
                    "list_name": {"type": "string"},
                    "from_library": _LIBRARY_FILTER,
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                    "library_item_id": {"type": "integer"},
                    "note": {"type": "string", "description": "Course study note (Markdown)"},
                    "group_title": {"type": "string", "description": "Course module title"},
                    "group_subtitle": {"type": "string", "description": "Course module subtitle"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_list_item",
            "description": (
                "Change one title's study note and/or course module on a Projectionist list or "
                "course (list_id or list_name, plus item_id, tmdb_id or title). Use it to organize "
                "an existing course into modules, or to record what the member took away after "
                "discussing a title — only after they agree. A curator course is copied into the "
                "member's own list on first edit. No confirmation token."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "list_id": {"type": "string"},
                    "list_name": {"type": "string"},
                    "item_id": {"type": "string"},
                    "title": {"type": "string"},
                    "tmdb_id": {"type": "integer"},
                    "note": {"type": "string", "description": "New study note (Markdown); replaces the old one"},
                    "group_title": {"type": "string"},
                    "group_subtitle": {"type": "string"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remove_from_list",
            "description": (
                "Remove a title from a named Projectionist curated list by item_id or tmdb/tvdb identity. "
                "Identify the list with list_id or list_name. No confirmation token."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "list_id": {"type": "string"},
                    "list_name": {"type": "string"},
                    "item_id": {"type": "string"},
                    "title": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "tmdb_id": {"type": "integer"},
                    "tvdb_id": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "upcoming_premieres",
            "description": (
                "List upcoming episode premieres for TV shows in the user's library "
                "with the date and episode."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer"},
                    "days_ahead": {
                        "type": "integer",
                        "description": "How many days ahead to include (default 14)",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_plex_collections",
            "description": (
                "List Plex collections (names only) in the movie and TV library sections. "
                "Leave media_type out to see both. To see what is inside one, call "
                "get_plex_collection_items."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_plex_collection_items",
            "description": (
                "The titles inside one Plex collection, with year, tmdb_id and whether each "
                "is in the library. Name the collection (partial names work) or pass its "
                "rating_key from list_plex_collections. Use this before saying a title is or "
                "isn't in a collection."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "collection": {"type": "string", "description": "Collection name."},
                    "collection_rating_key": {"type": "string"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 200},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_plex_collection",
            "description": (
                "Propose creating a PLEX-ONLY collection in the user's Plex library. "
                "This never creates a Projectionist collection or course — for those call "
                "create_list. Use only when the user explicitly asks for Plex. "
                "Returns a confirmation_token before any Plex write. "
                "The user confirms it with the Confirm button in the app."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Collection name"},
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "rating_keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional initial Plex rating keys to include",
                    },
                },
                "required": ["title", "media_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_to_plex_collection",
            "description": (
                "Propose adding owned titles to an existing Plex collection. "
                "Returns a confirmation_token before any Plex write. "
                "The user confirms it with the Confirm button in the app."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "collection_title": {
                        "type": "string",
                        "description": "Existing collection title (case-insensitive match)",
                    },
                    "collection_rating_key": {
                        "type": "string",
                        "description": "Existing collection rating key (preferred when known)",
                    },
                    "media_type": {"type": "string", "enum": ["movie", "show"]},
                    "rating_keys": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Plex rating keys to add",
                    },
                },
                "required": ["media_type", "rating_keys"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "confirm_pending_action",
            "description": (
                "Cancel a pending confirmation_token from a prior propose tool "
                "(add_to_radarr, add_to_sonarr, request_via_seerr, remove_from_arr, "
                "mark_bad_media, create_plex_collection, add_to_plex_collection) when the "
                "user declines. Pass confirmed=false. You cannot execute a proposal: the "
                "user confirms it with the Confirm button in the app. Never invent a token."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "confirmation_token": {
                        "type": "string",
                        "description": "Token returned by the propose tool",
                    },
                    "confirmed": {
                        "type": "boolean",
                        "description": "Pass false to cancel the proposal",
                    },
                },
                "required": ["confirmation_token"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_todays_anniversaries",
            "description": (
                "Surface film/show anniversaries from the library — titles whose release date "
                "month+day matches today. Returns items with anniversary context."
            ),
            "parameters": {
                "type": "object",
                "properties": {"limit": {"type": "integer", "description": "Max results (default 5)"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_library_snapshot",
            "description": (
                "Return a high-level summary of the library: total titles, movies vs shows, "
                "top genres, decade range, and estimated hidden gems (high rating, 0 views)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_tonight_picks",
            "description": (
                "Suggest unwatched titles for tonight, optionally filtered by max runtime. "
                "Prioritizes high taste-match titles under the runtime limit. "
                "Use when it's late and the user wants something short."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "max_runtime_minutes": {
                        "type": "integer",
                        "description": "Only return titles shorter than this runtime (minutes)",
                    },
                    "limit": {"type": "integer", "description": "Max results (default 5)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_double_feature",
            "description": (
                "Pick two complementary titles from the library for a double feature pairing. "
                "Returns a DoubleFeature structure with bridge text explaining the connection."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "theme": {
                        "type": "string",
                        "description": "Optional thematic hint for the pairing (e.g. 'noir', 'coming-of-age')",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "suggest_follow_ups",
            "description": (
                "Offer 2-4 concise, safe next user messages after a useful answer. "
                "Use after recommendation or gap results; this only renders reply chips and never performs an action."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "replies": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 2,
                        "maxItems": 4,
                    },
                },
                "required": ["replies"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "quick_pick_roulette",
            "description": (
                "Pick ONE unwatched title. Prefer a named watched_bridge explanation.sentence "
                "when a youth-safe (or household) bridge exists; otherwise return the title with "
                "an empty why — never 'Unwatched pick for you' or cosine labels."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "max_runtime_minutes": {
                        "type": "integer",
                        "description": "Only pick titles shorter than this runtime",
                    },
                    "genres": {
                        "type": "string",
                        "description": "Comma-separated genre filter",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consult_persona",
            "description": (
                "Ask a sibling curator (Scholar, Enthusiast, Concierge, or Companion) for a short quoted answer. "
                "Use sparingly for depth the active persona lacks — filmography/motif → Scholar; mood/comfort → Companion; "
                "acquire/where-to-get → Concierge; heat/tonight energy → Enthusiast. "
                "Max ONE consult per user turn; never nest consults. Quote the reply as "
                "\"I asked {Name} and they said …\" — do not silently merge. "
                "Unavailable for youth/guest. A pending result means you left a message: "
                "you may continue with your own take, but never invent their quote; any "
                "callback appears later as a separate addendum."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "persona": {
                        "type": "string",
                        "description": (
                            "Sibling to ask: Scholar, Enthusiast, Concierge, Companion "
                            "(or builtin ids academic-critic / enthusiastic-scout / classic-curator / night-owl-host)."
                        ),
                    },
                    "question": {
                        "type": "string",
                        "description": "Short question for the sibling (one beat, not a full thread).",
                    },
                    "title": {
                        "type": "string",
                        "description": "Optional title under discussion for specialty context.",
                    },
                    "media_type": {
                        "type": "string",
                        "enum": ["movie", "show"],
                        "description": "Optional media type for the title under discussion.",
                    },
                    "tmdb_id": {
                        "type": "integer",
                        "description": "Optional TMDB id when Concierge acquire path should run.",
                    },
                    "tvdb_id": {
                        "type": "integer",
                        "description": "Optional TVDB id for show acquire path.",
                    },
                    "mood": {
                        "type": "string",
                        "description": "Optional mood hint when consulting Companion.",
                    },
                },
                "required": ["persona", "question"],
            },
        },
    },
]


PLEX_COLLECTION_TOOL_NAMES = frozenset(
    {
        "list_plex_collections",
        "create_plex_collection",
        "add_to_plex_collection",
    }
)

SEERR_TOOL_NAMES = frozenset(
    {
        "request_via_seerr",
        "propose_acquire_path",
        "approve_seerr_request",
        "search_seerr_movie",
        "search_seerr_tv",
    }
)


# Owner-only and youth-blocked sets live in ``projectionist.authz`` so REST,
# agent tools, and confirmation tokens share one policy. Re-exported here for
# existing imports; hidden from callers and re-checked in ``ToolRegistry.execute``.
OWNER_ONLY_TOOL_NAMES = authz.OWNER_ONLY_TOOL_NAMES
YOUTH_BLOCKED_TOOL_NAMES = authz.YOUTH_BLOCKED_TOOL_NAMES
OWNER_ONLY_PENDING_ACTIONS = authz.OWNER_ONLY_PENDING_ACTIONS

# Hidden from Youth accounts while Youth memory is off (handlers also refuse).
YOUTH_MEMORY_TOOL_NAMES = frozenset(
    {"remember_about_user", "remember_preference", "recall_user_memory"}
)


def agent_acts_as_owner(settings: Settings, role: Optional[str]) -> bool:
    """Single-owner mode treats every caller as owner, matching ``require_role``."""
    return authz.acts_as_owner(settings, role)


def tool_policy_denial(
    name: str,
    settings: Settings,
    *,
    role: Optional[str],
    is_youth: bool,
    autoconfirm_adds: bool = False,
) -> Optional[str]:
    """Return a refusal reason when the caller may not use ``name``, else None."""
    return authz.tool_denial(
        name,
        is_owner=authz.acts_as_owner(settings, role),
        is_youth=is_youth,
        autoconfirm_adds=autoconfirm_adds,
    )


def build_tool_definitions(
    settings: Settings,
    *,
    role: Optional[str] = None,
    is_youth: bool = False,
    autoconfirm_adds: bool = False,
) -> List[Mapping[str, Any]]:
    """Return LLM tool schemas the caller may use.

    Feature-gated tools are omitted when disabled; owner-only and youth-blocked
    tools are omitted per ``tool_policy_denial``.
    """
    from projectionist.youth.memory_policy import curator_memory_paused

    omitted: set[str] = set(
        authz.hidden_tool_names(
            is_owner=authz.acts_as_owner(settings, role),
            is_youth=is_youth,
            autoconfirm_adds=autoconfirm_adds,
        )
    )
    if curator_memory_paused(settings, is_youth=is_youth):
        omitted |= YOUTH_MEMORY_TOOL_NAMES
    if not settings.features.plex_collections_enabled:
        omitted |= PLEX_COLLECTION_TOOL_NAMES
    if not settings.features.seerr_enabled:
        omitted |= SEERR_TOOL_NAMES
    # Live Studio drafts channels (pool + blocks); the one-loop channel tool is the classic engine's.
    omitted.add("create_live_channel" if settings.features.live_studio else "draft_live_channel")
    if not omitted:
        return list(TOOL_DEFINITIONS)
    return [
        tool
        for tool in TOOL_DEFINITIONS
        if str((tool.get("function") or {}).get("name") or "") not in omitted
    ]

