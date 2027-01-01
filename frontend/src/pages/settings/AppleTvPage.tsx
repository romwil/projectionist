import { useEffect, useState, type FormEvent } from "react";
import {
  approveDeviceCode,
  claimAppleTv,
  listPairedDevices,
  queryLibrary,
  revokeAppleTv,
  throwToAppleTv,
} from "../../api/client";
import type { ApiError, JsonObject } from "../../api/types";
import Button from "../../components/Button";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsPanel from "../../components/settings/SettingsPanel";
import { ActionError } from "../../components/states";
import DeviceApproval from "../../components/ownerCode/DeviceApproval";
import OwnerCodePanel from "../../components/ownerCode/OwnerCodePanel";
import { lookAtDeviceCode, type DeviceRequest } from "../../api/ownerCode";
import { loadAuthSnapshot } from "../../lib/authGate.js";

function errorText(error: unknown, fallback: string) {
  return error instanceof Error && error.message ? error.message : fallback;
}

type PairedTv = {
  id: string;
  label: string;
  kind: string;
  display_name: string;
  can_revoke: boolean;
  is_youth: boolean;
  created_at: number;
  last_used_at: number;
  last_from: string;
  shared_screen: boolean;
};

const KIND_LABEL: Record<string, string> = {
  tv: "Apple TV",
  mac: "Mac app",
  iphone: "iPhone app",
  ipad: "iPad app",
  browser: "Browser",
};

function asTv(row: JsonObject): PairedTv {
  return {
    id: String(row.id || ""),
    label: String(row.label || "Apple TV"),
    kind: String(row.kind || "tv"),
    display_name: String(row.display_name || ""),
    can_revoke: Boolean(row.can_revoke),
    is_youth: Boolean(row.is_youth),
    created_at: Number(row.created_at || 0),
    last_used_at: Number(row.last_used_at || row.last_seen_at || row.created_at || 0),
    last_from: String(row.last_from || "unknown"),
    shared_screen: Boolean(row.shared_screen) || String(row.kind || "") === "tv",
  };
}

function kindLabel(kind: string) {
  return KIND_LABEL[kind] || "Device";
}

function whereFrom(lastFrom: string) {
  if (lastFrom === "home") return "at home";
  if (lastFrom === "outside") return "away from home";
  return "";
}

function formatPaired(stamp: number) {
  if (!stamp) return "";
  const date = new Date(stamp * 1000);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
}

/** How long an approved TV may take to pick up its sign-in. */
const APPROVAL_MS = 5 * 60 * 1000;

/** Claim a code from the Apple TV, then send one title or station to it. */
export default function AppleTvPage() {
  const [code, setCode] = useState("");
  const [claiming, setClaiming] = useState(false);
  const [request, setRequest] = useState<DeviceRequest | null>(null);
  const [me, setMe] = useState<{ name: string; isOwner: boolean }>({ name: "you", isOwner: false });
  const [claimError, setClaimError] = useState("");
  const [claimStatus, setClaimStatus] = useState("");
  const [waitingFor, setWaitingFor] = useState<{ id: string; until: number } | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [devices, setDevices] = useState<PairedTv[] | null>(null);
  const [listError, setListError] = useState("");
  const [kind, setKind] = useState<"title" | "station">("title");
  const [mediaType, setMediaType] = useState<"movie" | "show">("movie");
  const [itemId, setItemId] = useState("");
  const [itemQuery, setItemQuery] = useState("");
  const [itemTitle, setItemTitle] = useState("");
  const [itemHits, setItemHits] = useState<
    Array<{ rating_key: string; title: string; media_type: string }>
  >([]);
  const [searching, setSearching] = useState(false);
  const [stationId, setStationId] = useState("");
  const [busyId, setBusyId] = useState("");
  const [actionError, setActionError] = useState("");
  const [actionStatus, setActionStatus] = useState("");

  /** The devices, or null when the list could not be read. */
  function loadDevices(): Promise<PairedTv[] | null> {
    return listPairedDevices()
      .then((data) => {
        const found = (data?.devices || []).map(asTv);
        setListError("");
        setDevices(found);
        return found;
      })
      .catch((error: unknown) => {
        setDevices([]);
        setListError(errorText(error, "Could not load paired TVs."));
        return null;
      });
  }

  useEffect(() => {
    void loadDevices();
    void loadAuthSnapshot().then((snap: any) => {
      setMe({
        name: String(snap?.user?.display_name || "you"),
        isOwner: Boolean(snap?.isOwner),
      });
    });
  }, []);

  /** The only way a wait ends, so an old error or a late check can't linger. */
  function endWait(status: string) {
    setWaitingFor(null);
    setClaimError("");
    setClaimStatus(status);
  }

  // The TV asks every two seconds and joins the list when it does. It has five minutes.
  // Nothing is checked while a cancel is on its way.
  useEffect(() => {
    if (!waitingFor || cancelling) return undefined;
    let timer = 0;
    let stopped = false;
    const look = async () => {
      const found = await loadDevices();
      if (stopped) return;
      if (found?.some((device) => device.id === waitingFor.id)) {
        endWait("That Apple TV is signed in as you.");
      } else if (found && Date.now() > waitingFor.until) {
        endWait("The TV did not pick up its sign-in. Enter the new code it shows.");
      } else {
        timer = window.setTimeout(() => void look(), 2000);
      }
    };
    void look();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [waitingFor, cancelling]);

  async function cancelApproval() {
    if (!waitingFor || cancelling) return;
    setCancelling(true);
    setClaimError("");
    try {
      await revokeAppleTv(waitingFor.id).catch((error: unknown) => {
        // Already gone: an earlier try got through and only its answer was lost.
        const status = (error as ApiError)?.status;
        if (status !== 404 && status !== 409) throw error;
      });
      endWait("Cancelled. That TV is not signed in.");
      await loadDevices();
    } catch (error: unknown) {
      setClaimError(errorText(error, "Could not cancel that TV."));
    } finally {
      setCancelling(false);
    }
  }

  async function look(event: FormEvent) {
    event.preventDefault();
    const trimmed = code.trim();
    if (!trimmed) return;
    setClaiming(true);
    setClaimError("");
    setClaimStatus("");
    try {
      setRequest(await lookAtDeviceCode(trimmed));
    } catch (error: unknown) {
      setClaimError(errorText(error, "That code did not work."));
    } finally {
      setClaiming(false);
    }
  }

  async function searchTitles() {
    const query = itemQuery.trim();
    if (!query) {
      setItemHits([]);
      return;
    }
    setSearching(true);
    setActionError("");
    try {
      const result = await queryLibrary({
        query,
        limit: 8,
        sort: "relevance",
      });
      const items = Array.isArray(result?.items) ? result.items : [];
      setItemHits(
        items
          .map((row: any) => ({
            rating_key: String(row.rating_key || row.id || ""),
            title: String(row.title || "A title"),
            media_type: String(row.media_type || mediaType),
          }))
          .filter((row: { rating_key: string }) => row.rating_key),
      );
    } catch (error: unknown) {
      setItemHits([]);
      setActionError(errorText(error, "Could not search the library."));
    } finally {
      setSearching(false);
    }
  }

  /** A rejection is shown by the approval itself. */
  async function approve(asked: DeviceRequest, ownerCode?: string) {
    if (asked.kind === "browser") {
      await approveDeviceCode(asked.code, ownerCode);
      setRequest(null);
      setCode("");
      setClaimStatus("That browser is signed in as you.");
      return;
    }
    const approved = (await claimAppleTv(asked.code, ownerCode)) as { device_id?: string };
    setRequest(null);
    setCode("");
    setClaimStatus("Approved. Waiting for the TV…");
    setWaitingFor({ id: String(approved?.device_id || ""), until: Date.now() + APPROVAL_MS });
  }

  async function send(deviceId: string) {
    setBusyId(deviceId);
    setActionError("");
    setActionStatus("");
    const payload =
      kind === "station"
        ? { kind: "station", station_id: stationId.trim() }
        : {
            kind: "title",
            media_type: mediaType,
            item_id: itemId.trim(),
            id_type: "rating_key",
          };
    try {
      await throwToAppleTv(deviceId, payload);
      setActionStatus("Sent. The TV opens it the next time it checks in.");
    } catch (error: unknown) {
      setActionError(errorText(error, "Could not send that to the TV."));
    } finally {
      setBusyId("");
    }
  }

  async function remove(deviceId: string, message?: string) {
    setBusyId(deviceId);
    setActionError("");
    setActionStatus("");
    try {
      await revokeAppleTv(deviceId);
      setActionStatus(message || "That Apple TV was removed. It will ask for a new code.");
      await loadDevices();
    } catch (error: unknown) {
      setActionError(errorText(error, "Could not remove that TV."));
    } finally {
      setBusyId("");
    }
  }

  const screens = (devices || []).filter((device) => device.kind === "tv");
  const yours = devices || [];

  return (
    <>
      <SettingsPageHeader
        title="Devices"
        testId="apple-tv-settings"
        lead="Enter the code on the TV. The person signed in here is who that TV becomes. A new browser or phone is listed below, and you can remove it."
      />

      <SettingsPanel title="Enter this code" testId="apple-tv-claim">
        {request ? (
          <DeviceApproval
            request={request}
            name={me.name}
            approve={(ownerCode) => approve(request, ownerCode)}
            onRefused={() => {
              setRequest(null);
              setCode("");
              setClaimStatus("Refused. That code no longer works.");
            }}
          />
        ) : (
          <form onSubmit={look}>
            <label className="settings-field" htmlFor="apple-tv-code">
              <span>Code on the TV</span>
              <input
                id="apple-tv-code"
                type="text"
                autoComplete="off"
                autoCapitalize="characters"
                spellCheck={false}
                value={code}
                disabled={claiming || Boolean(waitingFor)}
                onChange={(event) => setCode(event.target.value)}
                data-testid="apple-tv-code"
              />
            </label>
            <Button
              variant="primary"
              type="submit"
              disabled={claiming || Boolean(waitingFor) || !code.trim()}
              data-testid="apple-tv-claim-submit"
            >
              {claiming ? "Checking…" : "Continue"}
            </Button>
          </form>
        )}
        {claimError ? <ActionError message={claimError} testId="apple-tv-claim-error" /> : null}
        {claimStatus ? (
          <p className="field-help" data-testid="apple-tv-claim-status">
            {claimStatus}
          </p>
        ) : null}
        {waitingFor ? (
          <Button
            variant="neutral"
            disabled={cancelling}
            onClick={() => void cancelApproval()}
            data-testid="apple-tv-claim-cancel"
          >
            Cancel
          </Button>
        ) : null}
      </SettingsPanel>

      {me.isOwner ? <OwnerCodePanel /> : null}

      <SettingsPanel
        title="Your devices"
        lead="Signed in as you. Removing a device signs it out at once. It can ask to be let in again."
        testId="signed-in-devices"
      >
        {devices && yours.length === 0 ? (
          <p className="field-help" data-testid="signed-in-devices-empty">
            No device is signed in as you.
          </p>
        ) : null}
        {yours.map((device) => (
          <div key={device.id} data-testid={`signed-in-device-${device.id}`}>
            <p>
              {device.label}
              {device.shared_screen ? " · shared screen" : ""}
            </p>
            <p className="field-help">
              {kindLabel(device.kind)}
              {device.last_used_at ? ` · last used ${formatPaired(device.last_used_at)}` : ""}
              {whereFrom(device.last_from) ? ` · ${whereFrom(device.last_from)}` : ""}
            </p>
            {device.shared_screen ? (
              <p className="field-help">
                Removing the {device.label} signs it out for everyone at home.
              </p>
            ) : null}
            {device.can_revoke ? (
              <Button
                variant="danger"
                disabled={busyId === device.id}
                onClick={() => void remove(device.id, "That device was removed.")}
              >
                Remove
              </Button>
            ) : null}
          </div>
        ))}
      </SettingsPanel>

      <SettingsPanel
        title="Send something"
        lead="One title or one station. A removed TV will say so in plain language."
        testId="apple-tv-throw"
      >
        {listError ? (
          <p className="field-help" role="alert">
            {listError}
          </p>
        ) : null}
        {devices && screens.length === 0 ? (
          <p className="field-help" data-testid="apple-tv-empty">
            No Apple TV is paired yet.
          </p>
        ) : null}
        <label className="settings-field" htmlFor="apple-tv-kind">
          <span>What to send</span>
          <select
            id="apple-tv-kind"
            value={kind}
            onChange={(event) => setKind(event.target.value === "station" ? "station" : "title")}
          >
            <option value="title">A library title</option>
            <option value="station">A live station</option>
          </select>
        </label>
        {kind === "title" ? (
          <>
            <label className="settings-field" htmlFor="apple-tv-media-type">
              <span>Movie or show</span>
              <select
                id="apple-tv-media-type"
                value={mediaType}
                onChange={(event) => setMediaType(event.target.value === "show" ? "show" : "movie")}
              >
                <option value="movie">Movie</option>
                <option value="show">Show</option>
              </select>
            </label>
            <label className="settings-field" htmlFor="apple-tv-item">
              <span>Search the library</span>
              <input
                id="apple-tv-item"
                type="search"
                autoComplete="off"
                spellCheck={false}
                value={itemQuery}
                onChange={(event) => setItemQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    void searchTitles();
                  }
                }}
                data-testid="apple-tv-item"
              />
            </label>
            <button
              type="button"
              className="ghost"
              data-testid="apple-tv-search"
              disabled={searching || !itemQuery.trim()}
              onClick={() => void searchTitles()}
            >
              {searching ? "Searching…" : "Search"}
            </button>
            {itemTitle ? (
              <p className="field-help" data-testid="apple-tv-picked">
                Sending {itemTitle}
              </p>
            ) : null}
            {itemHits.length ? (
              <ul className="apple-tv-search-hits" data-testid="apple-tv-search-hits">
                {itemHits.map((hit) => (
                  <li key={hit.rating_key}>
                    <button
                      type="button"
                      className="ghost apple-tv-search-hit"
                      data-testid={`apple-tv-hit-${hit.rating_key}`}
                      onClick={() => {
                        setItemId(hit.rating_key);
                        setItemTitle(hit.title);
                        setMediaType(hit.media_type === "show" ? "show" : "movie");
                        setItemHits([]);
                      }}
                    >
                      {hit.title}
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </>
        ) : (
          <label className="settings-field" htmlFor="apple-tv-station">
            <span>Station</span>
            <input
              id="apple-tv-station"
              type="text"
              autoComplete="off"
              spellCheck={false}
              value={stationId}
              onChange={(event) => setStationId(event.target.value)}
              data-testid="apple-tv-station"
            />
          </label>
        )}
        {screens.map((device) => (
          <div key={device.id} data-testid={`apple-tv-device-${device.id}`}>
            <p>
              {device.label}
              {device.display_name ? ` · signed in as ${device.display_name}` : ""}
              {device.is_youth ? " · youth" : ""}
              {formatPaired(device.created_at)
                ? ` · paired ${formatPaired(device.created_at)}`
                : ""}
            </p>
            <Button
              variant="primary"
              disabled={
                busyId === device.id || (kind === "title" ? !itemId.trim() : !stationId.trim())
              }
              onClick={() => void send(device.id)}
            >
              {busyId === device.id ? "Sending…" : "Send to this TV"}
            </Button>
            {device.can_revoke ? (
              <Button
                variant="danger"
                disabled={busyId === device.id}
                onClick={() => void remove(device.id)}
              >
                Remove this TV
              </Button>
            ) : null}
          </div>
        ))}
        {actionError ? <ActionError message={actionError} testId="apple-tv-action-error" /> : null}
        {actionStatus ? (
          <p className="field-help" data-testid="apple-tv-action-status">
            {actionStatus}
          </p>
        ) : null}
      </SettingsPanel>
    </>
  );
}
