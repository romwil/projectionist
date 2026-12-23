import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import StatusPill from "../../../components/kit/StatusPill";
import { useConfirmModal } from "../../../hooks/useConfirmModal";
import useDragReorder from "../../../hooks/useDragReorder";
import {
  createStudioChannel,
  deleteStudioChannel,
  duplicateStudioChannel,
  importStudioChannels,
  listStudioChannels,
  patchStudioChannel,
  rebuildAllStudioChannels,
  rebuildStudioChannel,
  reorderStudioChannels,
  type StudioChannel,
  type StudioChannelList,
} from "../../../api/liveStudio";
import {
  airingTitle,
  channelBlurb,
  healthTone,
  rebuildAtLabel,
  renumbered,
  shortDate,
  tonightLine,
  upNextLine,
} from "../../../lib/liveStudio";
import { toast } from "../../../lib/toast";
import CuratorDraftDialog from "./CuratorDraftDialog";
import StudioLogo from "./StudioLogo";
import { studioPath } from "./studioContext";

const POLL_MS = 2000;

function errorText(error: unknown): string {
  return String((error as { message?: string })?.message || "Something went wrong. Try again.");
}

/**
 * Admin → Live, the Board (design/boards/live-studio/board.html). Every channel as a row:
 * logo, number, name, on now / up next, tonight, health, on/off and ⋯. Drag (or press and
 * hold on a phone, or arrow keys on the handle) reorders; the numbers follow the order.
 */
export default function LiveStudioBoard() {
  const navigate = useNavigate();
  const { confirm, modal } = useConfirmModal();
  const [searchParams, setSearchParams] = useSearchParams();
  const chatDraft = searchParams.get("draft");
  const [asking, setAsking] = useState(false);
  function closeDraft() {
    setAsking(false);
    if (chatDraft)
      setSearchParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          next.delete("draft");
          return next;
        },
        { replace: true },
      );
  }
  const [data, setData] = useState<StudioChannelList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [menuFor, setMenuFor] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await listStudioChannels();
      setData(next);
      setError(null);
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const channels = useMemo(() => data?.channels ?? [], [data]);
  const running = channels.some((c) => c.job?.state === "running");
  useEffect(() => {
    if (!running) return undefined;
    const timer = window.setTimeout(() => void load(), POLL_MS);
    return () => window.clearTimeout(timer);
  }, [running, data, load]);

  useEffect(() => {
    if (!menuFor) return undefined;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent && event.key !== "Escape") return;
      if (
        event instanceof MouseEvent &&
        (event.target as HTMLElement)?.closest?.("[data-lsb-menu]")
      )
        return;
      setMenuFor(null);
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [menuFor]);

  const byId = useMemo(() => new Map(channels.map((c) => [c.id, c])), [channels]);
  const drag = useDragReorder({
    ids: channels.map((c) => c.id),
    onCommit: (next, movedId) => void commitOrder(next, movedId),
  });
  const numbers = drag.dragging ? renumbered(channels, drag.order) : null;
  const rows = drag.order.map((id) => byId.get(id)).filter(Boolean) as StudioChannel[];

  async function commitOrder(next: string[], movedId: string) {
    const before = channels.map((c) => c.id);
    if (next.join() === before.join()) return;
    const nums = renumbered(channels, next);
    const moved = byId.get(movedId);
    const was = moved?.number;
    setData((prev) =>
      prev
        ? {
            ...prev,
            channels: next
              .map((id) => byId.get(id))
              .filter((c): c is StudioChannel => Boolean(c))
              .map((c) => ({ ...c, number: nums.get(c.id) ?? c.number })),
          }
        : prev,
    );
    try {
      await reorderStudioChannels(next, true);
      toast({
        text: `${moved?.name || "Channel"} is now ${nums.get(movedId)}${was != null ? ` (was ${was})` : ""}.`,
        tone: "success",
        actionLabel: "Undo",
        testId: "lsb-reorder-toast",
        actionTestId: "lsb-reorder-undo",
        onAction: () => {
          void reorderStudioChannels(before, true)
            .then(load)
            .catch((err) => toast({ text: errorText(err), tone: "error" }));
        },
      });
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    }
    await load();
  }

  function openStudio(id: string) {
    if (drag.consumeDrag()) return;
    navigate(studioPath(id));
  }

  async function toggle(channel: StudioChannel, on: boolean) {
    setData((prev) =>
      prev
        ? {
            ...prev,
            channels: prev.channels.map((c) => (c.id === channel.id ? { ...c, enabled: on } : c)),
          }
        : prev,
    );
    try {
      await patchStudioChannel(channel.id, { enabled: on });
      toast({
        text: on ? `${channel.name} is on air.` : `${channel.name} is off air.`,
        tone: "success",
      });
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    }
    await load();
  }

  async function rebuildAll() {
    const count = channels.filter((c) => c.enabled).length;
    if (count === 0) return;
    const ok = await confirm({
      title: "Rebuild all channels",
      body: `Rebuild the programme for all ${count} ${count === 1 ? "channel" : "channels"} on air? The next 6 hours and anything pinned stay as they are.`,
      confirmLabel: "Rebuild all",
    });
    if (!ok) return;
    setBusy("rebuild-all");
    try {
      const result = await rebuildAllStudioChannels();
      const n = result.started.length;
      toast({
        text: result.busy.length
          ? `Rebuilding ${n}; ${result.busy.length} already rebuilding.`
          : `Rebuilding ${n} ${n === 1 ? "channel" : "channels"}.`,
        tone: "success",
        testId: "lsb-rebuild-all-toast",
      });
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    } finally {
      setBusy(null);
    }
    await load();
  }

  async function newChannel() {
    const name = await confirm({
      title: "New channel",
      body: "Name it now; you'll pick what it plays in the Studio.",
      confirmLabel: "Create",
      prompt: { label: "Channel name", placeholder: "Example Channel" },
    });
    if (typeof name !== "string" || !name.trim()) return;
    setBusy("new");
    try {
      const created = await createStudioChannel({ name: name.trim().slice(0, 60) });
      navigate(studioPath(created.id, "pool"));
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    } finally {
      setBusy(null);
    }
  }

  async function importLineup() {
    setBusy("import");
    try {
      const result = await importStudioChannels();
      const n = result.imported.length;
      toast({ text: `Brought over ${n} ${n === 1 ? "channel" : "channels"}.`, tone: "success" });
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    } finally {
      setBusy(null);
    }
    await load();
  }

  async function menuAction(
    channel: StudioChannel,
    action: "duplicate" | "rebuild" | "open" | "delete",
  ) {
    setMenuFor(null);
    try {
      if (action === "open") {
        navigate(studioPath(channel.id));
        return;
      }
      if (action === "duplicate") {
        const copy = await duplicateStudioChannel(channel.id);
        toast({
          text: `Made a copy on ${copy.number}, off air until you switch it on.`,
          tone: "success",
        });
      } else if (action === "rebuild") {
        await rebuildStudioChannel(channel.id);
        toast({ text: `Rebuilding ${channel.name}.`, tone: "success" });
      } else {
        const ok = await confirm({
          title: `Delete ${channel.name}?`,
          body: "Its pool, schedule and programme go with it. This can't be undone.",
          confirmLabel: "Delete channel",
          danger: true,
        });
        if (!ok) return;
        await deleteStudioChannel(channel.id);
        toast({ text: `Deleted ${channel.name}.`, tone: "success" });
      }
    } catch (err) {
      toast({ text: errorText(err), tone: "error" });
    }
    await load();
  }

  const board = data?.board;
  const notes = board?.needs_a_look ?? [];

  return (
    <div className="lsb" data-testid="live-studio-board">
      <div className="lsb-head">
        <div>
          <p className="lsb-sub lsb-sub--desk">
            Your channels. Drag to reorder; the number follows the order.
          </p>
          {board ? (
            <p className="lsb-sub lsb-sub--phone">
              {board.on_air} of {board.total} on air
              {board.built_to_ms ? ` · built to ${shortDate(board.built_to_ms)}` : ""}
            </p>
          ) : null}
        </div>
        <div className="lsb-actions">
          <button
            type="button"
            className="btn btn-secondary btn-md"
            data-testid="lsb-rebuild-all"
            disabled={busy != null || channels.length === 0}
            onClick={() => void rebuildAll()}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              refresh
            </span>
            {busy === "rebuild-all" ? "Rebuilding…" : "Rebuild all"}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-md lsb-ask"
            data-testid="lsb-ask-curator"
            onClick={() => setAsking(true)}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              auto_awesome
            </span>
            Ask the curator for a channel
          </button>
          <button
            type="button"
            className="btn btn-primary btn-md"
            data-testid="lsb-new-channel"
            disabled={busy != null}
            onClick={() => void newChannel()}
          >
            <span className="material-symbols-outlined" aria-hidden="true">
              add
            </span>
            New channel
          </button>
        </div>
      </div>

      {error ? (
        <p className="lsb-error" role="alert">
          {error}
        </p>
      ) : null}

      {board && channels.length > 0 ? (
        <div className="lsb-stats" data-testid="lsb-stats">
          <div className="lsb-stat">
            <div className="lsb-eyebrow">On air</div>
            <div className="lsb-stat-big">
              {board.on_air} <span>of {board.total} channels</span>
            </div>
          </div>
          <div className="lsb-stat">
            <div className="lsb-eyebrow">Programme built to</div>
            <div className="lsb-stat-big">
              {board.built_to_ms ? shortDate(board.built_to_ms).toUpperCase() : "—"}
            </div>
          </div>
          <div className="lsb-stat">
            <div className="lsb-eyebrow">Next rebuild</div>
            <div className="lsb-stat-big">
              {rebuildAtLabel(board.next_rebuild_at)} <span>nightly</span>
            </div>
          </div>
          <div
            className={`lsb-stat${notes.length ? " lsb-stat--warn" : ""}`}
            data-testid="lsb-needs-a-look"
          >
            <div className="lsb-eyebrow">{notes.length ? "Needs a look" : "All good"}</div>
            <div className="lsb-stat-notes">
              {notes.length
                ? notes.slice(0, 3).map((n) => <div key={n.text}>{n.text}</div>)
                : "Every channel on air is healthy."}
            </div>
          </div>
        </div>
      ) : null}

      {data && channels.length === 0 ? (
        <div className="lsb-empty" data-testid="lsb-empty">
          <h2>No Live Studio channels yet</h2>
          <p>
            Bring today’s channels over as they are (numbers and names stay), or start a new one.
          </p>
          <div className="lsb-actions">
            <button
              type="button"
              className="btn btn-primary btn-md"
              data-testid="lsb-import"
              disabled={busy != null}
              onClick={() => void importLineup()}
            >
              {busy === "import" ? "Bringing them over…" : "Bring my channels over"}
            </button>
          </div>
        </div>
      ) : null}

      {channels.length > 0 ? (
        <div
          className={`lsb-table${drag.dragging ? " is-dragging" : ""}`}
          role="list"
          aria-label="Channels"
          data-testid="lsb-table"
          {...drag.containerProps}
        >
          <div className="lsb-row lsb-row--head" aria-hidden="true">
            <span />
            <span />
            <span>No.</span>
            <span>Channel</span>
            <span>On now</span>
            <span>Tonight</span>
            <span>Health</span>
            <span>On air</span>
            <span />
          </div>
          {rows.map((channel) => {
            const number = numbers?.get(channel.id) ?? channel.number;
            const onNow = channel.enabled ? channel.on_now : null;
            const health = channel.health;
            return (
              <div
                key={channel.id}
                role="listitem"
                {...drag.rowProps(channel.id)}
                className={`lsb-row${drag.dragId === channel.id ? " is-lifted" : ""}${channel.enabled ? "" : " is-off"}`}
                data-testid={`lsb-row-${channel.id}`}
                onClick={(e) => {
                  if ((e.target as HTMLElement).closest("button, input, label, [data-lsb-menu]"))
                    return;
                  openStudio(channel.id);
                }}
              >
                <button
                  type="button"
                  className="lsb-handle"
                  aria-label={`Move ${channel.name} (arrow keys)`}
                  data-testid={`lsb-handle-${channel.id}`}
                  {...drag.handleProps(channel.id)}
                >
                  <span className="material-symbols-outlined" aria-hidden="true">
                    drag_indicator
                  </span>
                </button>
                <StudioLogo channel={channel} numberOverride={number} />
                <span className="lsb-num" data-testid={`lsb-num-${channel.id}`}>
                  {number}
                </span>
                <div className="lsb-name">
                  <a
                    href={studioPath(channel.id)}
                    className="lsb-name-link"
                    onClick={(e) => {
                      e.preventDefault();
                      openStudio(channel.id);
                    }}
                  >
                    <span className="lsb-num lsb-num--phone">{number}</span>
                    {channel.name}
                  </a>
                  <div className="lsb-mut lsb-desk">{channelBlurb(channel)}</div>
                  <div className="lsb-mut lsb-phone">
                    {onNow ? airingTitle(onNow) : "Off air"} · {health.label}
                  </div>
                </div>
                <div className="lsb-desk">
                  {onNow ? (
                    <>
                      <div className="lsb-onnow">
                        <span className="lsb-live-dot" aria-label="Live" />
                        <b>{airingTitle(onNow)}</b>
                      </div>
                      <div className="lsb-mut">{upNextLine(channel)}</div>
                    </>
                  ) : (
                    <div className="lsb-mut3">{channel.enabled ? "Nothing on air" : "Off air"}</div>
                  )}
                </div>
                <div className="lsb-mut lsb-tonight lsb-desk">{tonightLine(channel)}</div>
                <div className="lsb-desk">
                  <StatusPill tone={healthTone(health)} testId={`lsb-health-${channel.id}`}>
                    {health.label}
                  </StatusPill>
                </div>
                <label className="settings-switch lsb-switch">
                  <input
                    type="checkbox"
                    role="switch"
                    checked={channel.enabled}
                    aria-label={`${channel.name} on air`}
                    data-testid={`lsb-switch-${channel.id}`}
                    onChange={(e) => void toggle(channel, e.target.checked)}
                  />
                  <span className="settings-switch-track" aria-hidden="true" />
                </label>
                <div className="lsb-more lsb-desk" data-lsb-menu>
                  <button
                    type="button"
                    className="lsb-ibtn"
                    aria-label={`More for ${channel.name}`}
                    aria-haspopup="menu"
                    aria-expanded={menuFor === channel.id}
                    data-testid={`lsb-more-${channel.id}`}
                    onClick={() => setMenuFor(menuFor === channel.id ? null : channel.id)}
                  >
                    <span className="material-symbols-outlined" aria-hidden="true">
                      more_horiz
                    </span>
                  </button>
                  {menuFor === channel.id ? (
                    <div className="lsb-menu" role="menu" data-testid={`lsb-menu-${channel.id}`}>
                      <button
                        type="button"
                        role="menuitem"
                        className="account-menu-item"
                        onClick={() => void menuAction(channel, "duplicate")}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          content_copy
                        </span>
                        Duplicate
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="account-menu-item"
                        onClick={() => void menuAction(channel, "rebuild")}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          refresh
                        </span>
                        Rebuild programme
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="account-menu-item"
                        onClick={() => void menuAction(channel, "open")}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          tune
                        </span>
                        Open in Studio
                      </button>
                      <div className="account-menu-sep" role="separator" />
                      <button
                        type="button"
                        role="menuitem"
                        className="account-menu-item"
                        data-tone="danger"
                        data-testid={`lsb-delete-${channel.id}`}
                        onClick={() => void menuAction(channel, "delete")}
                      >
                        <span className="material-symbols-outlined" aria-hidden="true">
                          delete
                        </span>
                        Delete channel
                      </button>
                    </div>
                  ) : null}
                </div>
              </div>
            );
          })}
        </div>
      ) : null}
      {channels.length > 1 ? (
        <p className="lsb-hint lsb-phone">Press and hold a channel to reorder</p>
      ) : null}
      {modal}
      {asking || chatDraft ? <CuratorDraftDialog draftId={chatDraft} onClose={closeDraft} /> : null}
    </div>
  );
}
