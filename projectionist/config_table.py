"""Owner choices and internal state stored in ``curator_system_config``.

``config_store`` (``settings.json``) is not the only place an owner setting
lives. The house letter, the curator’s name, the language-model mirror, and
the active lens use ``db.get_config`` / ``db.set_config``. Every key the
app reads or writes there is listed here so the Admin settings map can give
owner choices a home, and so a new key cannot land unclassified.

``PUT /api/system-config`` still writes any non-empty key. The owner screens
today write ``curator_name`` through that route. The route also special-cases
``active_lens_id``. Restricting the route would be a behaviour change; this
module only classifies keys.
"""

from __future__ import annotations

# Owner-facing config-table keys. Each must have a home in adminSettingsMap.ts.
OWNER_CONFIG_KEYS = frozenset(
    {
        "weekly_letter_settings",
        "curator_name",
        "llm_provider",
        "llm_model",
        "llm_base_url",
        # Household-wide. The owner sets it through PUT /api/lenses/active
        # and PUT /api/system-config. Chat and the curator read it.
        "active_lens_id",
    }
)

# Cursors, caches, first-run flags, and other state with no owner screen.
INTERNAL_CONFIG_KEYS = frozenset(
    {
        "setup_state",
        "ingress_detection_snapshot",
        "setup_unlock",
        "owner_claim",
        "first_run_setup_state",
        "finish_setup_hide",
        "finish_setup_remote_read",
        "env_owner_status",
        "subtitle_backfill",
        "subtitle_opensubtitles_paused_until",
        "cached_purge_candidates",
        "plot_neighbors_cursor",
        "idle_bootstrap_completed",
        "idle_bootstrap_queue",
        "arrival_notifications_last_seen_at",
        "rematch_skipped_ids",
        # When an older version's TMDB data was found, and when the owner agreed to delete it.
        "tmdb_leftovers",
        "active_context_hash",
        # Read with a default of on. No owner control writes it today.
        "telemetry_enabled",
    }
)


def classified_config_keys() -> frozenset[str]:
    """Every config-table key the classification test accepts."""
    return OWNER_CONFIG_KEYS | INTERNAL_CONFIG_KEYS
