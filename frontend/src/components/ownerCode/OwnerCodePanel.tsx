import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getOwnerCode, type OwnerCodeStatus } from "../../api/ownerCode";
import { setOwnerCodeReminder } from "../../hooks/useOwnerCodeReminder";
import Button from "../Button";
import SettingsPanel from "../settings/SettingsPanel";
import OwnerCodeSetup from "./OwnerCodeSetup";

/** The owner's own code, on Settings → Devices. `?owner-code=1` opens the sheet. */
export default function OwnerCodePanel() {
  const [status, setStatus] = useState<OwnerCodeStatus | null>(null);
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let live = true;
    // Members and households without sign-in have no owner code, so nothing shows.
    getOwnerCode()
      .then((found) => live && setStatus(found))
      .catch(() => {});
    return () => {
      live = false;
    };
  }, []);

  if (!status?.available) return null;
  const sheet = open || params.get("owner-code") === "1";

  function close() {
    setOpen(false);
    setParams(
      (now) => {
        now.delete("owner-code");
        return now;
      },
      { replace: true },
    );
  }

  const left = status.recovery_codes_left;
  return (
    <SettingsPanel
      title="Owner code"
      lead="A code from an authenticator app, so a stolen Plex password isn’t enough to get in."
      testId="owner-code-panel"
    >
      <p className="field-help" data-testid="owner-code-status">
        {status.set_up
          ? `On. ${left} recovery ${left === 1 ? "code" : "codes"} left.`
          : "Not set up yet."}{" "}
        {status.mode === "off" ? (
          <>
            Plex and SSO sign-ins don’t ask for it until you choose that in{" "}
            <Link to="/admin/people/sign-in">Admin → People → Sign-in</Link>.
          </>
        ) : null}
      </p>
      <Button
        variant={status.set_up ? "neutral" : "primary"}
        data-testid="owner-code-open"
        onClick={() => setOpen(true)}
      >
        {status.set_up ? "Replace my code" : "Set up my code"}
      </Button>
      {sheet ? (
        <OwnerCodeSetup
          replacing={status.set_up}
          onClose={close}
          onDone={(next) => {
            setStatus(next);
            setOwnerCodeReminder(next.remind);
            close();
          }}
        />
      ) : null}
    </SettingsPanel>
  );
}
