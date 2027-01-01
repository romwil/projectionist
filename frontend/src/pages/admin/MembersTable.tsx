import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import InlineAlert from "../../components/InlineAlert";
import { getPersona, listInvites } from "../../api/client";
import KitIcon from "../../components/kit/KitIcon";
import StatusPill, { type StatusTone } from "../../components/kit/StatusPill";
import { formatLastSignIn, memberRoleLine, memberStatus } from "../../lib/adminMembers";

/**
 * Admin → Members table (design/boards/settings-admin/admin-members): Member,
 * Curator, Last sign-in, Status and an overflow menu that holds every action
 * the old wide table showed inline. Pending invites are rows at the end.
 */

type Member = { [key: string]: any };
type Invite = {
  id: string;
  status: string;
  expires_at: number;
  role: string;
  is_youth: boolean;
  email?: string | null;
};

type Handlers = {
  handleUserRoleChange?: (id: string, role: string) => void;
  handleUserDisableToggle?: (entry: Member) => void;
  handleYouthModeToggle?: (entry: Member) => void;
  handleAutoconfirmAddsToggle?: (entry: Member) => void;
  handleUserRemove?: (entry: Member) => void;
  handleUserSyncSeerr?: (entry: Member) => void;
  handleUserResetPassword?: (entry: Member) => void;
};

function MemberMenu({
  entry,
  isSelf,
  handlers,
}: {
  entry: Member;
  isSelf: boolean;
  handlers: Handlers;
}) {
  const ref = useRef<HTMLDetailsElement>(null);
  const name = entry.display_name || entry.id;
  const close = () => ref.current?.removeAttribute("open");
  const act = (fn?: () => void) => {
    close();
    fn?.();
  };

  useEffect(() => {
    const onDown = (event: MouseEvent) => {
      if (ref.current?.open && !ref.current.contains(event.target as Node)) close();
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && ref.current?.open) close();
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  return (
    <details className="members-menu" ref={ref} data-testid={`user-menu-${entry.id}`}>
      <summary aria-label={`More for ${name}`} data-testid={`user-menu-button-${entry.id}`}>
        <KitIcon name="more_horiz" size={18} />
      </summary>
      <div className="members-menu-panel" role="menu">
        <label className="members-menu-field">
          <span>Role</span>
          <select
            aria-label={`Role for ${name}`}
            value={entry.role}
            disabled={isSelf && entry.role === "owner"}
            onChange={(event) => handlers.handleUserRoleChange?.(entry.id, event.target.value)}
          >
            <option value="owner">Owner</option>
            <option value="member">Member</option>
          </select>
        </label>
        <button
          type="button"
          role="menuitem"
          data-testid={`user-youth-mode-${entry.id}`}
          disabled={isSelf}
          onClick={() => act(() => handlers.handleYouthModeToggle?.(entry))}
        >
          {entry.is_youth ? "Turn Youth mode off" : "Set Youth mode"}
        </button>
        {entry.role !== "owner" && !entry.is_youth ? (
          <label className="members-menu-check" data-testid={`user-adds-${entry.id}`}>
            <input
              type="checkbox"
              data-testid={`user-autoconfirm-adds-${entry.id}`}
              aria-label={`Let ${name} add to Radarr and Sonarr without your confirm`}
              checked={Boolean(entry.autoconfirm_adds)}
              onChange={() => handlers.handleAutoconfirmAddsToggle?.(entry)}
            />
            <span>Adds without my confirm</span>
          </label>
        ) : null}
        <button
          type="button"
          role="menuitem"
          data-testid={`user-sync-seerr-${entry.id}`}
          onClick={() => act(() => handlers.handleUserSyncSeerr?.(entry))}
        >
          {entry.seerr_linked || entry.seerr_user_id ? "Sync Seerr again" : "Link to Seerr"}
        </button>
        {entry.auth_method === "local" ? (
          <button
            type="button"
            role="menuitem"
            data-testid={`user-reset-password-${entry.id}`}
            onClick={() => act(() => handlers.handleUserResetPassword?.(entry))}
          >
            Reset password
          </button>
        ) : null}
        <button
          type="button"
          role="menuitem"
          data-testid={`user-disable-${entry.id}`}
          disabled={isSelf}
          onClick={() => act(() => handlers.handleUserDisableToggle?.(entry))}
        >
          {entry.disabled ? "Enable" : "Disable"}
        </button>
        <button
          type="button"
          role="menuitem"
          className="members-menu-danger"
          data-testid={`user-remove-${entry.id}`}
          disabled={isSelf}
          onClick={() => act(() => handlers.handleUserRemove?.(entry))}
        >
          Remove
        </button>
      </div>
    </details>
  );
}

export default function MembersTable({
  managedUsers,
  usersLoading,
  selfId,
  youthRating,
  alert,
  handlers,
}: {
  managedUsers: Member[];
  usersLoading: boolean;
  selfId?: string;
  youthRating?: string;
  alert?: { type?: string; message?: string } | null;
  handlers: Handlers;
}) {
  const [curator, setCurator] = useState("");
  const [invites, setInvites] = useState<Invite[]>([]);

  useEffect(() => {
    let alive = true;
    getPersona()
      .then((persona: any) => {
        if (alive) setCurator(String(persona?.curator_name || "").trim());
      })
      .catch(() => undefined);
    listInvites({ status: "pending" })
      .then((body: any) => {
        if (alive) setInvites(Array.isArray(body?.items) ? body.items : []);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  return (
    <div className="members" data-testid="user-management">
      <div className="members-actions">
        <Link className="ghost" to="/admin/people/invites" data-testid="members-invite-link">
          Invite link
        </Link>
        <Link className="primary" to="/admin/people/invites#create-invite" data-testid="members-invite">
          <KitIcon name="person_add" size={18} />
          Invite someone
        </Link>
      </div>
      {alert ? (
        <InlineAlert type={alert.type} message={alert.message} testId="multi-user-alert" />
      ) : null}
      {usersLoading ? <p className="wizard-note">Loading members…</p> : null}
      {!usersLoading && managedUsers.length === 0 ? (
        <p className="wizard-note" data-testid="users-empty-state">
          Household members appear after Sign in with Plex
        </p>
      ) : null}
      {managedUsers.length || invites.length ? (
        <div className="kit-card kit-card--rows members-card">
          <table className="kit-table members-table" data-testid="users-table">
            <thead>
              <tr>
                <th scope="col">Member</th>
                <th scope="col">Curator</th>
                <th scope="col">Last sign-in</th>
                <th scope="col">Devices</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className="sr-only">More</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {managedUsers.map((entry) => {
                const status = memberStatus(entry);
                const name = entry.display_name || "—";
                return (
                  <tr
                    key={entry.id}
                    className={entry.disabled ? "user-row-disabled" : undefined}
                    data-testid={`user-row-${entry.id}`}
                  >
                    <td>
                      <div className="members-who">
                        <span className="members-av" aria-hidden="true">
                          {String(name).trim().charAt(0).toUpperCase() || "?"}
                        </span>
                        <div>
                          <b>{name}</b>
                          <span>{memberRoleLine(entry, youthRating)}</span>
                        </div>
                      </div>
                    </td>
                    <td>{curator || "—"}</td>
                    <td className="members-dim">{formatLastSignIn(entry.last_login_at)}</td>
                    <td className="members-dim">
                      <Link to="/settings/devices" data-testid={`user-devices-${entry.id}`}>
                        {Number(entry.device_count || 0)}
                      </Link>
                    </td>
                    <td>
                      <StatusPill
                        tone={status.tone as StatusTone}
                        testId={`user-status-${entry.id}`}
                      >
                        {status.label}
                      </StatusPill>
                    </td>
                    <td className="members-more">
                      <MemberMenu entry={entry} isSelf={entry.id === selfId} handlers={handlers} />
                    </td>
                  </tr>
                );
              })}
              {invites.map((invite) => (
                <tr key={`invite-${invite.id}`} data-testid={`invite-row-${invite.id}`}>
                  <td>
                    <div className="members-who">
                      <span className="members-av members-av--invite" aria-hidden="true">
                        <KitIcon name="mail" size={18} />
                      </span>
                      <div>
                        <b>{invite.email || "Invite link"}</b>
                        <span>
                          {invite.is_youth ? "Youth" : invite.role === "owner" ? "Owner" : "Member"}{" "}
                          · expires{" "}
                          {new Date(invite.expires_at * 1000).toLocaleDateString([], {
                            month: "short",
                            day: "numeric",
                          })}
                        </span>
                      </div>
                    </div>
                  </td>
                  <td>—</td>
                  <td className="members-dim">Not joined yet</td>
                  <td>
                    <StatusPill tone="warn">Invite sent</StatusPill>
                  </td>
                  <td className="members-more">
                    <Link
                      className="members-more-link"
                      to="/admin/people/invites"
                      aria-label="Manage invites"
                    >
                      <KitIcon name="more_horiz" size={18} />
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
