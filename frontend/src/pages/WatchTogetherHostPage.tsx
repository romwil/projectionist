import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { renderSVG } from "uqr";
import {
  closeBrowserTab,
  decideQueuedSend,
  getAuthMe,
  heartbeatBrowserTab,
  listHouseholdPeers,
  listQueuedSends,
  patchSharedSession,
  readJoinCode,
  readSharedSession,
} from "../api/client";
import type { JsonObject } from "../api/types";
import Button from "../components/Button";
import LibraryPlayer from "../components/theater/LibraryPlayer";
import { ActionError, Skeleton } from "../components/states";
import AppShell from "../layouts/AppShell";
import {
  joinShareUrl,
  peopleHere,
  personInitial,
} from "../lib/sessionRemote";

const TAB_KEY = "pj-watch-together-tab";
const RETRY_MS = [3000, 10000, 30000];

type QueuedSend = { id: string; sender_name: string };

function guestIds(session: JsonObject): string[] {
  return Array.isArray(session.guests) ? session.guests.map(String).filter(Boolean) : [];
}

/** This browser tab is the Watch together screen. Closing it ends the room. */
export default function WatchTogetherHostPage() {
  const { sessionId = "" } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const start = (location.state || {}) as { tabId?: string; ratingKey?: string };
  const tabId = String(start.tabId || sessionStorage.getItem(TAB_KEY) || "");
  const [ratingKey, setRatingKey] = useState(String(start.ratingKey || ""));
  const [title, setTitle] = useState("");
  const [code, setCode] = useState("");
  const [showQr, setShowQr] = useState(false);
  const [here, setHere] = useState<{ id: string; name: string }[]>([]);
  const [queued, setQueued] = useState<QueuedSend[]>([]);
  const [started, setStarted] = useState(false);
  const [ended, setEnded] = useState(false);
  const [reconnect, setReconnect] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const lostAt = useRef(0);
  const retry = useRef(0);

  const share = joinShareUrl(
    typeof window !== "undefined" ? window.location.origin : "",
    tabId,
    code,
  );
  const qrSvg = useMemo(() => {
    if (!share || !showQr) return "";
    try {
      return renderSVG(share, { ecc: "H", border: 2 });
    } catch {
      return "";
    }
  }, [share, showQr]);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const session = await readSharedSession(sessionId);
      setRatingKey(String(session.rating_key || ratingKey));
      setTitle(String(session.title || "").trim());
      const ticket = await readJoinCode(sessionId).catch(() => null);
      if (ticket?.code) setCode(String(ticket.code));
      const me = await getAuthMe();
      const names: Record<string, string> = {};
      const userId = String(me?.user?.id || "");
      const myName = String(me?.user?.display_name || "").trim();
      if (userId && myName) names[userId] = myName;
      const peers = await listHouseholdPeers().catch(() => null);
      const items = Array.isArray((peers as { items?: unknown } | null)?.items)
        ? ((peers as { items: JsonObject[] }).items)
        : [];
      for (const row of items) {
        const id = String(row.id || "").trim();
        const name = String(row.display_name || "").trim();
        if (id && name) names[id] = name;
      }
      setHere(peopleHere([String(session.owner_id || ""), ...guestIds(session)], names));
      const sends = await listQueuedSends(sessionId).catch(() => null);
      setQueued(
        (sends?.sends || []).map((row) => ({
          id: String(row.id || ""),
          sender_name: String(row.sender_name || "Someone"),
        })),
      );
    } catch (err) {
      setEnded(true);
      setError(err instanceof Error && err.message ? err.message : "The room has ended.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // Reload when the session id changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    if (!tabId || ended) return undefined;
    let cancelled = false;
    const beat = async () => {
      try {
        await heartbeatBrowserTab(tabId);
        if (!cancelled) {
          setReconnect("");
          lostAt.current = 0;
          retry.current = 0;
        }
      } catch {
        if (cancelled) return;
        if (!lostAt.current) lostAt.current = Date.now();
        const wait = RETRY_MS[Math.min(retry.current, RETRY_MS.length - 1)];
        retry.current += 1;
        setReconnect(`Lost the connection to home. Reconnecting; everyone is paused. Trying again in ${Math.round(wait / 1000)}.`);
        void patchSharedSession(sessionId, { state: "paused" }).catch(() => undefined);
        if (Date.now() - lostAt.current > 120000) {
          void closeBrowserTab(tabId).catch(() => undefined);
          setEnded(true);
        }
      }
    };
    void beat();
    const timer = window.setInterval(() => void beat(), 20000);
    const onHide = () => {
      void closeBrowserTab(tabId).catch(() => undefined);
    };
    window.addEventListener("pagehide", onHide);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      window.removeEventListener("pagehide", onHide);
    };
  }, [tabId, ended, sessionId]);

  async function endRoom() {
    if (tabId) await closeBrowserTab(tabId).catch(() => undefined);
    sessionStorage.removeItem(TAB_KEY);
    setEnded(true);
    navigate("/explore");
  }

  async function decide(sendId: string, decision: "keep" | "switch" | "remove") {
    await decideQueuedSend(sessionId, { decision, send_id: sendId });
    const sends = await listQueuedSends(sessionId).catch(() => null);
    setQueued(
      (sends?.sends || []).map((row) => ({
        id: String(row.id || ""),
        sender_name: String(row.sender_name || "Someone"),
      })),
    );
    if (decision === "switch") void load();
  }

  if (ended) {
    return (
      <AppShell>
        <div className="watch-host" data-testid="watch-host-ended">
          <h1>The room has ended.</h1>
          <p>This tab closed. Your place is saved.</p>
          {ratingKey ? (
            <Link className="title-cta title-cta-primary" to={`/watch/${encodeURIComponent(ratingKey)}`}>
              Keep watching here
            </Link>
          ) : null}
          <Link to="/explore">Back to Explore</Link>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell>
      <div className="watch-host" data-testid="watch-host">
        {loading ? <Skeleton kind="row" count={3} testId="watch-host-loading" label="Opening the room" /> : null}
        <p className="rooms-v3-kicker">Watch together · this tab</p>
        <h1 data-testid="watch-host-title">{title || "Watch together"}</h1>
        {reconnect ? (
          <p className="watch-host-reconnect" data-testid="watch-host-reconnect">
            {reconnect}
          </p>
        ) : null}
        {code ? (
          <div className="rooms-v3-join">
            <p className="rooms-v3-code" data-testid="watch-host-code">
              {code}
            </p>
            <button type="button" className="ghost" data-testid="watch-host-qr-toggle" onClick={() => setShowQr((v) => !v)}>
              {showQr ? "Hide QR" : "Show QR"}
            </button>
            {qrSvg ? (
              <div
                className="rooms-v3-qr"
                data-testid="watch-host-qr"
                role="img"
                aria-label="Join code QR"
                dangerouslySetInnerHTML={{ __html: qrSvg }}
              />
            ) : null}
          </div>
        ) : null}
        {here.length <= 1 ? (
          <p data-testid="watch-host-alone">Nobody’s here yet. Share the code, or start on your own.</p>
        ) : (
          <ul className="rooms-v3-here" data-testid="watch-host-here" aria-label="Who is here">
            {here.map((person) => (
              <li key={person.id} title={person.name}>
                {personInitial(person.name)}
              </li>
            ))}
          </ul>
        )}
        {queued.map((item) => (
          <div key={item.id} className="watch-host-queue" data-testid={`watch-host-queue-${item.id}`}>
            <p>{item.sender_name} sent a title. It is up next.</p>
            <Button variant="secondary" onClick={() => void decide(item.id, "keep")}>
              Keep for after this
            </Button>
            <Button variant="primary" onClick={() => void decide(item.id, "switch")}>
              Switch now, for everyone
            </Button>
            <Button variant="secondary" onClick={() => void decide(item.id, "remove")}>
              Remove
            </Button>
          </div>
        ))}
        {error ? <ActionError message={error} testId="watch-host-error" /> : null}
        <div className="watch-host-actions">
          <Button variant="secondary" data-testid="watch-host-end" onClick={() => void endRoom()}>
            End room
          </Button>
          <Button
            variant="primary"
            data-testid="watch-host-start"
            onClick={() => setStarted(true)}
          >
            Start
          </Button>
        </div>
        {started && ratingKey ? (
          <div className="watch-theater-shell" data-theater-mode="true">
            <LibraryPlayer
              key={ratingKey}
              ratingKey={ratingKey}
              popout={false}
              onShrink={undefined}
              onAfterPopout={undefined}
              onPlayhead={undefined}
            />
          </div>
        ) : null}
      </div>
    </AppShell>
  );
}
