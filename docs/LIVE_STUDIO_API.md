# Live Studio: the programme contract for clients

What a client (web, Apple TV, iPhone, iPad, Mac) needs to show and play Live Studio channels. Server side only: this describes routes and fields, not any client's screens.

## Turning it on

`GET /api/features`:

- `capabilities.live_studio` is the contract version. `1` is everything on this page. `0` or a missing name means an older server: play Live channels as plain programmes and ignore the fields below.
- `features.live_studio` (signed-in payload) says whether this household turned Live Studio on. With it off, channels come from the older schedule and none of these fields appear.

Every field below is additive. A client that ignores them still plays: it just plays straight through station IDs and breaks.

## The guide

`GET /api/live-channels/guide?hours=N` and `GET /api/live-channels/on-now` return channels the signed-in member may watch. Each programme row adds:

| Field | Meaning |
|-------|---------|
| `airing_id` | The airing this row belongs to, or `null` (not a Live Studio channel). |
| `why` | The scheduler's short reason ("From Two dramas"), or `null`. |
| `special` | `true` for a special the owner placed (a watch party, a premiere). |
| `layout` | `null`, or `{ident_ms, breaks: [{at_ms, len_ms}]}`: a station ID of `ident_ms` before the programme, and breaks at `at_ms` into the file, `len_ms` long. `stop` already includes them. |

Channels carry `icon_url`. For a Live Studio channel without an uploaded logo it points at the PNG logo route below, so every channel has a logo.

### Who sees a channel

A youth member sees only youth-safe channels, and only programmes within their rating limit. An owner can also limit a channel to chosen members. A member who isn't chosen doesn't get the channel in the guide, on-now or the Live source count, and the channel's tune, stream, captions, why and logo routes answer `404`, the same as a channel that doesn't exist. Owners see every channel.

## Why an airing is on

`GET /api/live-studio/channels/{channel_id}/airings/{airing_id}/why` returns

```json
{"airing_id": "…", "why": "From Two dramas", "because": "Airing because: from Two dramas on Example Channel.", "by": "schedule"}
```

`by` is `curator` when the household's language model expanded the reason, else `schedule`. Answers `404` when the member can't see the airing.

## Tuning

`POST /api/live-channels/tune` with `{"channel_id": "…"}` answers with one of three parts of the airing. Each answer has `ends_at` (epoch seconds): tune again then.

1. **Station ID.** `is_flex: true`, `slate: true`, no `stream_url`, and
   `ident: {name, number, logo_url, up_next, starts_at}`. Show the channel's card (logo, name, "Up next") until `ident.starts_at`, which equals `ends_at`.
2. **Break.** `is_flex: true`, `break: true`, `next_title`. Play the filler clip in `stream_url` when there is one; with none, `reason: "card_only"` or `"no_filler"` and a slate ("Back after the break: …"). Retune at `ends_at`.
3. **The programme.** `stream_url` and `offset_ms` as before. When a break comes later in this programme, `cut_at` (epoch seconds) says when: stop and tune again at `cut_at`. With no `cut_at`, play to `ends_at`.

A client that ignores `cut_at` plays through the breaks; the next tune after the programme still lands on the right airing.

## Logos

`GET /api/live-studio/logos/{channel_id}?size=256` (signed in) returns the channel's uploaded logo, or the auto logo drawn as a square PNG. Auto sizes are 64, 128, 256 and 512 px; other sizes round to the nearest of those. Cached for a day (`Cache-Control: private, max-age=86400`).

## Viewing

Each tune into a Live Studio programme is logged once per member and airing, so the owner sees who watches a channel and when (Look & health → Viewing). Clients need to do nothing for this: tuning is the signal. Kept 90 days; see [PRIVACY.md](PRIVACY.md).
