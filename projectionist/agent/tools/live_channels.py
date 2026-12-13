"""Curator agent tool for creating a Live channel from a plain-text description."""

from __future__ import annotations

from projectionist.agent.tools._helpers import (
    Any,
    Dict,
    Mapping,
    json,
)


class LiveChannelsToolsMixin:
    async def _tool_create_live_channel(self, args: Mapping[str, Any]) -> str:
        if (
            self.settings.features.multi_user_enabled
            and (self.user_role or "") != "owner"
        ):
            return json.dumps(
                {"error": "Only the household owner can create Live channels."}
            )
        if not self.settings.features.live_channels_enabled:
            return json.dumps(
                {"error": "Live Channels is currently turned off in Settings → Live."}
            )
        description = str(args.get("description") or "").strip()
        if not description:
            return json.dumps({"error": "description is required"})
        name = str(args.get("name") or "").strip()
        try:
            channel_number = int(args.get("channel_number") or 0)
        except (TypeError, ValueError):
            channel_number = 0
        programming_mode = str(args.get("programming_mode") or "").strip()
        media_scope = str(args.get("media_scope") or "").strip()
        preview = bool(args.get("preview"))

        from projectionist.live_channels.curator_channel import (
            create_channel_from_description,
            propose_channel_from_description,
        )

        try:
            if preview:
                proposal = propose_channel_from_description(
                    self.db,
                    self.settings,
                    description,
                    preferred_name=name,
                    channel_number=channel_number,
                    programming_mode=programming_mode,
                    media_scope=media_scope,
                )
                return json.dumps(
                    {
                        "ok": True,
                        "preview": True,
                        "name": proposal["name"],
                        "number": proposal["number"],
                        "media_scope": proposal["media_scope"],
                        "programming_mode": proposal["programming_mode"],
                        "matched_count": proposal["matched_count"],
                        "program_count": proposal["program_count"],
                        "sample_titles": proposal["sample_titles"],
                    }
                )
            result = create_channel_from_description(
                self.db,
                self.settings,
                description,
                name=name,
                channel_number=channel_number,
                programming_mode=programming_mode,
                media_scope=media_scope,
            )
        except ValueError as error:
            return json.dumps({"error": str(error)})

        if not result.get("ok"):
            return json.dumps(result)

        channel_id = str(result.get("channel_id") or "")
        channel_name = str(result.get("name") or "Live Channel")
        self.record_action_result(
            action_type="create_live_channel",
            status="ok",
            label=f"Created channel {channel_name}",
            target={
                "type": "live_channel",
                "id": channel_id,
                "label": "Open in Live Guide",
                "url": f"/live?channel={channel_id}&mode=guide",
            },
        )
        return json.dumps(result)
