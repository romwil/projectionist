import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  approveAccessRequest,
  createInvite,
  denyAccessRequest,
  listAccessRequests,
  listInvites,
  listPlexUsersForInvite,
  revokeInvite,
} from "../api/client";
import AdminStatusStrip from "../components/admin/AdminStatusStrip";
import InviteJoinRules from "../components/admin/InviteJoinRules";
import StatusPill, { type StatusTone } from "../components/kit/StatusPill";

function requestStatusTone(status?: string): StatusTone {
  if (status === "approved") return "ok";
  if (status === "pending") return "warn";
  if (status === "denied") return "err";
  return "mut";
}

const DEFAULT_METHODS = ["plex", "oidc", "local"];

type AccessRequest = {
  id: string;
  status?: string;
  display_name?: string;
  email?: string;
  message?: string;
  created_at?: number;
};

type Invite = {
  id: string;
  status?: string;
  role?: string;
  is_youth?: boolean;
  email?: string;
  allowed_methods?: string[];
  expires_at?: number;
};

type ApproveOptions = {
  role: string;
  is_youth: boolean;
  allowed_methods: string[];
};

type ItemsPayload<T> = {
  items?: T[];
  join_path?: string;
  join_url?: string;
  emailed?: boolean;
};

function errorMessage(err: unknown, fallback: string) {
  return err instanceof Error ? (err as { message?: string }).message : String(err || fallback);
}

function formatShortDate(epochSeconds?: number): string {
  if (!epochSeconds) return "—";
  return new Date(epochSeconds * 1000).toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
  });
}

/**
 * Owner inbox for Projectionist-owned request-access queue + invite links
 * (Admin → Access, design/boards/settings-admin/admin-access.html).
 */
export default function AccessRequestsPage() {
  const [items, setItems] = useState<AccessRequest[]>([]);
  const [invites, setInvites] = useState<Invite[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [feedback, setFeedback] = useState("");
  const [busyId, setBusyId] = useState("");
  const [joinLink, setJoinLink] = useState("");
  const [plexUsers, setPlexUsers] = useState<
    { id: string; name: string; linked_to?: string | null; available?: boolean }[]
  >([]);
  const [pickedPlex, setPickedPlex] = useState("");

  const [createRole, setCreateRole] = useState("member");
  const [createYouth, setCreateYouth] = useState(false);
  const [createEmail, setCreateEmail] = useState("");
  const [createMethods, setCreateMethods] = useState<string[]>(DEFAULT_METHODS);
  const [approveOptions, setApproveOptions] = useState<Record<string, ApproveOptions>>({});

  const reload = useCallback(() => {
    setLoading(true);
    Promise.all([listAccessRequests(), listInvites()])
      .then(([requests, inviteData]: [ItemsPayload<AccessRequest>, ItemsPayload<Invite>]) => {
        setItems((requests?.items || []) as AccessRequest[]);
        setInvites((inviteData?.items || []) as Invite[]);
        setError("");
      })
      .catch((err: unknown) => setError((errorMessage as any)(err, "Could not load access.")))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    reload();
    listPlexUsersForInvite()
      .then((body) => setPlexUsers(Array.isArray(body?.items) ? body.items : []))
      .catch(() => setPlexUsers([]));
  }, [reload]);

  function optionsFor(id: string) {
    return (
      approveOptions[id] || {
        role: "member",
        is_youth: false,
        allowed_methods: DEFAULT_METHODS,
      }
    );
  }

  function patchOptions(id: string, patch: Partial<ApproveOptions>) {
    setApproveOptions((prev) => ({
      ...prev,
      [id]: { ...optionsFor(id), ...patch },
    }));
  }

  async function handleApprove(id: string) {
    setBusyId(id);
    setFeedback("");
    setJoinLink("");
    try {
      const opts = optionsFor(id);
      const result = (await approveAccessRequest(id, {
        role: opts.role,
        is_youth: opts.is_youth,
        allowed_methods: opts.allowed_methods,
      })) as ItemsPayload<AccessRequest>;
      const path = result?.join_path || result?.join_url || "";
      if (path) {
        setJoinLink(path.startsWith("http") ? path : `${window.location.origin}${path}`);
      }
      setFeedback(
        result?.emailed
          ? "Approved and emailed the join link."
          : "Approved. Copy the join link below and share it.",
      );
      reload();
    } catch (err: any) {
      setFeedback((errorMessage as any)(err, "Approve failed."));
    } finally {
      setBusyId("");
    }
  }

  async function handleDeny(id: string) {
    setBusyId(id);
    setFeedback("");
    try {
      await denyAccessRequest(id);
      setFeedback("Request denied. Matching identities cannot redeem invites.");
      reload();
    } catch (err: any) {
      setFeedback((errorMessage as any)(err, "Deny failed."));
    } finally {
      setBusyId("");
    }
  }

  async function handleDenyAll() {
    const pending = items.filter((item) => item.status === "pending");
    if (!pending.length) return;
    setBusyId("deny-all");
    setFeedback("");
    try {
      for (const item of pending) {
        await denyAccessRequest(item.id);
      }
      setFeedback(
        pending.length === 1
          ? "Request denied. Matching identities cannot redeem invites."
          : `Declined ${pending.length} requests.`,
      );
      reload();
    } catch (err: any) {
      setFeedback((errorMessage as any)(err, "Deny failed."));
      reload();
    } finally {
      setBusyId("");
    }
  }

  async function submitCreateInvite() {
    if (busyId === "create" || createMethods.length === 0) return;
    setBusyId("create");
    setFeedback("");
    setJoinLink("");
    try {
      const result = (await createInvite({
        role: createRole,
        is_youth: createYouth,
        email: createEmail.trim() || undefined,
        allowed_methods: createMethods,
        expected_plex_user_id: pickedPlex || undefined,
      })) as ItemsPayload<Invite>;
      const path = result?.join_path || result?.join_url || "";
      if (path) {
        setJoinLink(path.startsWith("http") ? path : `${window.location.origin}${path}`);
      }
      setFeedback(
        result?.emailed
          ? "Invite created and emailed."
          : "Invite created. Copy the join link below.",
      );
      setCreateEmail("");
      reload();
    } catch (err: any) {
      setFeedback((errorMessage as any)(err, "Could not create invite."));
    } finally {
      setBusyId("");
    }
  }

  function handleCreateInvite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitCreateInvite();
  }

  async function handleRevoke(id: string) {
    setBusyId(id);
    setFeedback("");
    try {
      await revokeInvite(id);
      setFeedback("Invite withdrawn.");
      reload();
    } catch (err: any) {
      setFeedback((errorMessage as any)(err, "Revoke failed."));
    } finally {
      setBusyId("");
    }
  }

  async function copyJoinLink() {
    if (!joinLink) return;
    try {
      await navigator.clipboard.writeText(joinLink);
      setFeedback("Join link copied.");
    } catch {
      setFeedback("Could not copy — select the link manually.");
    }
  }

  function toggleMethod(method: string) {
    setCreateMethods((prev) => {
      const next = new Set(prev);
      if (next.has(method)) next.delete(method);
      else next.add(method);
      return Array.from(next);
    });
  }

  const pendingInvites = invites.filter((i) => i.status === "pending");
  const pendingRequests = items.filter((item) => item.status === "pending");

  return (
    <div className="dash-page settings-stack" data-testid="access-requests-page">
      <AdminStatusStrip testId="people-invites-status">
        {`${pendingRequests.length} waiting ${pendingRequests.length === 1 ? "request" : "requests"}, ${pendingInvites.length} open ${pendingInvites.length === 1 ? "invite" : "invites"}.`}
      </AdminStatusStrip>
      <div className="ay-page-head">
        <header className="settings-page-header" data-testid="access-requests-header">
          <h1 className="settings-page-title">Invites &amp; requests</h1>
          <p className="settings-page-lead">
            Who can get in. Sign-in methods live on People → Sign-in.
          </p>
        </header>
        <button
          type="button"
          className="primary"
          data-testid="invite-create-submit"
          disabled={busyId === "create" || createMethods.length === 0}
          onClick={() => void submitCreateInvite()}
        >
          {busyId === "create" ? "Creating…" : "Create invite"}
        </button>
      </div>

      {loading ? <p className="status status-secondary">Loading…</p> : null}
      {error ? <p className="error">{error}</p> : null}
      {feedback ? (
        <p className="status status-success" data-testid="access-requests-feedback">
          {feedback}
        </p>
      ) : null}

      <InviteJoinRules />

      <div className="ay-g2">
        <div className="ay-stack">
          <section className="ay-card" data-testid="access-methods-card">
            <p className="ay-ch">Methods this invite may use</p>

            <div className="ay-row">
              <div className="ay-row-copy">
                <p className="ay-row-title">Sign in with Plex</p>
                <p className="ay-row-desc">For members who already have Plex accounts.</p>
              </div>
              <div className="ay-row-actions">
                <button
                  type="button"
                  role="switch"
                  aria-checked={createMethods.includes("plex")}
                  aria-label="Sign in with Plex"
                  data-testid="invite-create-method-plex"
                  className={`kit-switch ${createMethods.includes("plex") ? "is-on" : ""}`}
                  onClick={() => toggleMethod("plex")}
                />
              </div>
            </div>

            <div className="ay-row">
              <div className="ay-row-copy">
                <p className="ay-row-title">Single sign-on (OIDC)</p>
                <p className="ay-row-desc">For households using an identity provider.</p>
              </div>
              <div className="ay-row-actions">
                <button
                  type="button"
                  role="switch"
                  aria-checked={createMethods.includes("oidc")}
                  aria-label="Single sign-on (OIDC)"
                  data-testid="invite-create-method-oidc"
                  className={`kit-switch ${createMethods.includes("oidc") ? "is-on" : ""}`}
                  onClick={() => toggleMethod("oidc")}
                />
              </div>
            </div>

            <div className="ay-row">
              <div className="ay-row-copy">
                <p className="ay-row-title">Username and password</p>
                <p className="ay-row-desc">
                  Local account credentials for members without Plex or SSO.
                </p>
              </div>
              <div className="ay-row-actions">
                <button
                  type="button"
                  role="switch"
                  aria-checked={createMethods.includes("local")}
                  aria-label="Username and password"
                  data-testid="invite-create-method-local"
                  className={`kit-switch ${createMethods.includes("local") ? "is-on" : ""}`}
                  onClick={() => toggleMethod("local")}
                />
              </div>
            </div>
          </section>

          <section className="ay-card" data-testid="access-create-invite">
            <p className="ay-ch">New invite</p>
            <form onSubmit={handleCreateInvite}>
              <div className="ay-row">
                <div className="ay-row-copy">
                  <label className="ay-row-title" htmlFor="invite-create-email">
                    Email (optional)
                  </label>
                  <p className="ay-row-desc">Sends the link when Mail is set up.</p>
                </div>
                <input
                  id="invite-create-email"
                  type="email"
                  className="ay-inp"
                  data-testid="invite-create-email"
                  value={createEmail}
                  onChange={(e) => setCreateEmail(e.target.value)}
                  placeholder="name@example.com"
                />
              </div>

              <div className="ay-row">
                <div className="ay-row-copy">
                  <label className="ay-row-title" htmlFor="invite-create-role">
                    Role
                  </label>
                  <p className="ay-row-desc">Access level for the invited member.</p>
                </div>
                <select
                  id="invite-create-role"
                  className="ay-sel"
                  data-testid="invite-create-role"
                  value={createRole}
                  onChange={(e) => setCreateRole(e.target.value)}
                >
                  <option value="member">Member</option>
                </select>
              </div>

              <div className="ay-row">
                <div className="ay-row-copy">
                  <p className="ay-row-title">Youth mode</p>
                  <p className="ay-row-desc">Youth-safe library and a curator you choose.</p>
                </div>
                <div className="ay-row-actions">
                  <button
                    type="button"
                    role="switch"
                    aria-checked={createYouth}
                    aria-label="Youth mode"
                    data-testid="invite-create-youth"
                    className={`kit-switch ${createYouth ? "is-on" : ""}`}
                    onClick={() => setCreateYouth((prev) => !prev)}
                  />
                </div>
              </div>

              <div className="ay-row" data-testid="invite-plex-user">
                <div className="ay-row-copy">
                  <p className="ay-row-title">Their Plex user</p>
                  <p className="ay-row-desc">
                    So their watch history lines up. They won’t need a Plex password to join.
                  </p>
                </div>
              </div>
              <div className="ay-stack" data-testid="invite-plex-picker">
                {plexUsers.map((plex) => {
                  const blocked = plex.available === false;
                  return (
                    <label
                      key={plex.id}
                      className="ay-row"
                      data-testid={`invite-plex-${plex.id}`}
                      style={blocked ? { opacity: 0.45 } : undefined}
                    >
                      <input
                        type="radio"
                        name="invite-plex-user"
                        value={plex.id}
                        disabled={blocked}
                        checked={pickedPlex === plex.id}
                        onChange={() => setPickedPlex(plex.id)}
                      />
                      <span>{plex.name}</span>
                      <span style={{ marginLeft: "auto" }}>
                        {blocked
                          ? plex.linked_to === "a pending invite"
                            ? "already named on an invite"
                            : `linked to ${plex.linked_to || "another member"}`
                          : "on your Plex server"}
                      </span>
                    </label>
                  );
                })}
                <label className="ay-row" data-testid="invite-plex-none">
                  <input
                    type="radio"
                    name="invite-plex-user"
                    value=""
                    checked={pickedPlex === ""}
                    onChange={() => setPickedPlex("")}
                  />
                  <span>No Plex user</span>
                  <span style={{ marginLeft: "auto" }}>they can connect one later</span>
                </label>
              </div>

              <div className="ay-row" data-testid="access-join-link">
                <div className="ay-row-copy">
                  <p className="ay-row-title">Join link</p>
                  <p className="ay-row-desc">Shown once. Copy it now.</p>
                </div>
                <div className="ay-row-actions">
                  <button
                    type="button"
                    className="ghost"
                    data-testid="access-join-link-copy"
                    disabled={!joinLink}
                    onClick={copyJoinLink}
                  >
                    Copy link
                  </button>
                </div>
              </div>

              {joinLink ? (
                <div className="ay-link-row">
                  <input
                    readOnly
                    value={joinLink}
                    aria-label="One-time join link"
                    data-testid="access-join-link-input"
                  />
                </div>
              ) : null}
            </form>
          </section>
        </div>

        <div className="ay-stack">
          <section className="ay-card">
            <p className="ay-ch">Access requests</p>
            {pendingRequests.length ? (
              <button
                type="button"
                className="ghost"
                data-testid="access-deny-all"
                disabled={busyId === "deny-all"}
                onClick={() => void handleDenyAll()}
              >
                {busyId === "deny-all" ? "Declining…" : "Decline all"}
              </button>
            ) : null}
            {!loading && !items.length ? (
              <p className="ay-empty" data-testid="access-requests-empty">
                No access requests yet.
              </p>
            ) : (
              <div className="ay-tbl-wrap">
                <table className="ay-tbl" data-testid="access-request-list">
                  <thead>
                    <tr>
                      <th>Who</th>
                      <th>Asked</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item) => {
                      const opts = optionsFor(item.id);
                      const initial = (item.display_name || item.email || "?")
                        .charAt(0)
                        .toUpperCase();
                      return (
                        <tr key={item.id} data-testid={`access-request-${item.id}`}>
                          <td>
                            <div className="ay-who">
                              <span className="ay-av" aria-hidden="true">
                                {initial}
                              </span>
                              <div className="ay-who-meta">
                                <strong>
                                  {item.display_name || "Household guest"}{" "}
                                  {item.status && item.status !== "pending" ? (
                                    <StatusPill tone={requestStatusTone(item.status)}>
                                      {item.status}
                                    </StatusPill>
                                  ) : null}
                                </strong>
                                <span className="ay-who-sub">
                                  {item.message || item.email || "Wants to join the household"}
                                </span>
                                {item.status === "pending" ? (
                                  <div className="ay-inline-opts">
                                    <label>
                                      <span>Role </span>
                                      <select
                                        data-testid={`access-approve-role-${item.id}`}
                                        value={opts.role}
                                        onChange={(e) =>
                                          patchOptions(item.id, { role: e.target.value })
                                        }
                                      >
                                        <option value="member">Member</option>
                                      </select>
                                    </label>
                                    <label>
                                      <input
                                        type="checkbox"
                                        data-testid={`access-approve-youth-${item.id}`}
                                        checked={opts.is_youth}
                                        onChange={(e) =>
                                          patchOptions(item.id, { is_youth: e.target.checked })
                                        }
                                      />{" "}
                                      Youth
                                    </label>
                                  </div>
                                ) : null}
                              </div>
                            </div>
                          </td>
                          <td className="ay-muted">{formatShortDate(item.created_at)}</td>
                          <td>
                            {item.status === "pending" ? (
                              <div className="ay-row-actions">
                                <button
                                  type="button"
                                  className="primary"
                                  disabled={busyId === item.id}
                                  data-testid={`access-approve-${item.id}`}
                                  onClick={() => handleApprove(item.id)}
                                >
                                  Approve
                                </button>
                                <button
                                  type="button"
                                  className="ghost"
                                  disabled={busyId === item.id}
                                  data-testid={`access-deny-${item.id}`}
                                  onClick={() => handleDeny(item.id)}
                                >
                                  Decline
                                </button>
                              </div>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="ay-card">
            <p className="ay-ch">Pending invites</p>
            {!loading && !pendingInvites.length ? (
              <p className="ay-empty" data-testid="invites-empty">
                No pending invites.
              </p>
            ) : (
              <div className="ay-tbl-wrap">
                <table className="ay-tbl" data-testid="invite-list">
                  <thead>
                    <tr>
                      <th>Invite</th>
                      <th>Expires</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {pendingInvites.map((item) => (
                      <tr key={item.id} data-testid={`invite-${item.id}`}>
                        <td>
                          <strong>{item.email || "Link only"}</strong>
                          {item.is_youth ? <span className="ay-muted"> · youth</span> : null}
                          <span className="ay-who-sub">
                            {(item.allowed_methods || []).join(", ")}
                          </span>
                        </td>
                        <td className="ay-muted">{formatShortDate(item.expires_at)}</td>
                        <td>
                          <div className="ay-row-actions">
                            <button
                              type="button"
                              className="ghost"
                              disabled={busyId === item.id}
                              data-testid={`invite-revoke-${item.id}`}
                              onClick={() => handleRevoke(item.id)}
                            >
                              Withdraw
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
