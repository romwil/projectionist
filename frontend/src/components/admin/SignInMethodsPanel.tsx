import { useEffect, useState } from "react";
import { checkRecoveryCode, getSettings, getSignInMethods, saveSettings } from "../../api/client";
import { ActionError } from "../states";

type MethodsPayload = {
  passkeys_enabled?: boolean;
  plex_login_enabled?: boolean;
  plex_locked?: boolean;
  plex_lock_reason?: string;
  members_without_another_way?: { id: string; display_name: string; reason: string }[];
  plex_method_deadline?: string;
  recovery?: { last_practised_at?: number | null; reset_command?: string };
};

/** Admin · People · Sign-in extras: Plex lock, members without another way, recovery practice. */
export default function SignInMethodsPanel() {
  const [methods, setMethods] = useState<MethodsPayload | null>(null);
  const [code, setCode] = useState("");
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const [showReset, setShowReset] = useState(false);
  const [deadline, setDeadline] = useState("");

  useEffect(() => {
    getSignInMethods()
      .then((body) => {
        const next = body as MethodsPayload;
        setMethods(next);
        setDeadline(String(next.plex_method_deadline || ""));
      })
      .catch(() => setMethods(null));
  }, []);

  if (!methods) return null;

  const practised = methods.recovery?.last_practised_at
    ? new Date(methods.recovery.last_practised_at * 1000).toLocaleString()
    : "never";

  return (
    <div data-testid="sign-in-methods-panel">
      {methods.plex_locked ? (
        <p className="wizard-note" data-testid="plex-lock-reason">
          {methods.plex_lock_reason}
        </p>
      ) : null}

      <section data-testid="plex-method-deadline">
        <h3>Ask members to add another way in</h3>
        <p className="wizard-note">
          Anyone who still signs in only with Plex is asked to add a passkey or a password. They can
          skip until this date.
        </p>
        <label>
          <span>Ask by</span>
          <input
            type="date"
            data-testid="plex-method-deadline-input"
            value={deadline}
            onChange={(event) => setDeadline(event.target.value)}
          />
        </label>
        <button
          type="button"
          className="ghost"
          data-testid="plex-method-deadline-save"
          onClick={() => {
            void getSettings()
              .then((current) =>
                saveSettings({
                  ...(current as Record<string, unknown>),
                  auth: {
                    ...(((current as { auth?: Record<string, unknown> }).auth || {}) as Record<
                      string,
                      unknown
                    >),
                    plex_method_deadline: deadline,
                  },
                }),
              )
              .then(() => getSignInMethods().then((body) => setMethods(body as MethodsPayload)));
          }}
        >
          Save the date
        </button>
      </section>

      <section data-testid="members-without-another-way">
        <h3>Members without another way in</h3>
        {(methods.members_without_another_way || []).length === 0 ? (
          <p className="wizard-note">Everyone has a passkey, a password, or a sign-in code.</p>
        ) : (
          (methods.members_without_another_way || []).map((member) => (
            <p key={member.id} className="wizard-note" data-testid={`plex-only-${member.id}`}>
              {member.display_name || "A member"}: {member.reason}
            </p>
          ))
        )}
      </section>

      <section data-testid="recovery-practice">
        <h3>Practise getting back in</h3>
        <p className="wizard-note">
          If you lose your phone, you will need a recovery code or the reset command on the server.
          Try it now while it is calm.
        </p>
        <label>
          <span>Use a recovery code</span>
          <input
            data-testid="recovery-practice-code"
            value={code}
            onChange={(event) => setCode(event.target.value)}
            autoComplete="off"
          />
        </label>
        <button
          type="button"
          className="ghost"
          data-testid="recovery-practice-check"
          onClick={() => {
            setError("");
            setStatus("");
            void checkRecoveryCode(code)
              .then(() => {
                setStatus("That code matches. It was not used up.");
                return getSignInMethods();
              })
              .then((body) => setMethods(body as MethodsPayload))
              .catch((checkError: unknown) => {
                setError(
                  checkError instanceof Error && checkError.message
                    ? checkError.message
                    : "That recovery code didn't match.",
                );
              });
          }}
        >
          Check a code
        </button>
        <button
          type="button"
          className="ghost"
          data-testid="recovery-practice-show-reset"
          onClick={() => setShowReset((open) => !open)}
        >
          Show how
        </button>
        {showReset ? (
          <p className="wizard-note" data-testid="recovery-reset-command">
            Run on the server itself, never from a web page:{" "}
            <code>{methods.recovery?.reset_command}</code>
          </p>
        ) : null}
        <p className="wizard-note" data-testid="recovery-last-practised">
          Last practised: {practised}
        </p>
        {status ? <p className="status">{status}</p> : null}
        {error ? <ActionError message={error} testId="recovery-practice-error" /> : null}
      </section>
    </div>
  );
}
