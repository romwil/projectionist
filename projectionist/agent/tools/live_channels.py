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

    async def _tool_draft_live_channel(self, args: Mapping[str, Any]) -> str:
        """Live Studio: draft a channel (pool + blocks) from a sentence; the owner accepts it in the Studio."""
        if self.settings.features.multi_user_enabled and (self.user_role or "") != "owner":
            return json.dumps({"error": "Only the household owner can draft Live channels."})
        if not (self.settings.features.live_channels_enabled and self.settings.features.live_studio):
            return json.dumps({"error": "Live Studio is off. Turn it on in Admin → Live."})
        sentence = str(args.get("sentence") or args.get("description") or "").strip()
        if len(sentence) < 3:
            return json.dumps({"error": "sentence is required"})

        import asyncio

        from projectionist.live_channels.studio_draft import DraftError
        from projectionist.web.live_studio_routes import build_draft

        try:
            draft = await asyncio.to_thread(
                build_draft, self.settings, self.db, user_id=str(self.user_id or ""), sentence=sentence
            )
        except DraftError as error:
            # Rewording the same request never helps: tell the owner why, in this reply.
            return json.dumps({"error": str(error), "stop_retrying": True})

        channel = draft["channel"]
        url = f"/admin/live-channels?draft={draft['id']}"
        self.record_action_result(
            action_type="draft_live_channel",
            status="ok",
            label=f"Drafted {channel['name']}",
            target={"type": "live_channel_draft", "id": draft["id"], "label": "Open in Live Studio", "url": url},
        )
        return json.dumps(
            {
                "ok": True,
                "saved": False,
                "name": channel["name"],
                "summary": draft["summary"],
                "sources": [s.get("label") or s.get("kind") for s in channel.get("sources") or []],
                "blocks": [
                    {k: b.get(k) for k in ("label", "days", "start_min", "end_min", "pattern")}
                    for b in channel.get("blocks") or []
                ],
                "first_airings": [a.get("title") for a in draft["airings"][:5]],
                "warnings": draft["warnings"],
                "open_url": url,
                "note": "Not saved yet. The owner opens it in Live Studio to accept or tweak it.",
            }
        )
