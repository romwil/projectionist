import { useEffect, useState } from "react";
import {
  getProxySettings,
  putProxySettings,
  type ProxyKind,
  type ProxySettings,
} from "../../api/client";

const KINDS: { value: ProxyKind; label: string }[] = [
  { value: "none", label: "Nothing" },
  { value: "cloudflare", label: "Cloudflare Tunnel" },
  { value: "forwarded", label: "Caddy, nginx or another proxy" },
];

/** Which proxy passes visitors on, so people behind it are told apart (Admin → System → Network). */
export default function ProxyInFront({
  onStatus,
}: {
  onStatus: (status: { type: string; message: string }) => void;
}) {
  const [saved, setSaved] = useState<ProxySettings | null>(null);
  const [kind, setKind] = useState<ProxyKind>("none");
  const [address, setAddress] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    getProxySettings()
      .then((state) => {
        if (!live || !Array.isArray(state?.addresses)) return;
        const seen = state.unrecognised;
        setSaved(state);
        setKind(seen && !state.from_env ? seen.kind : state.kind);
        setAddress(seen && !state.from_env ? seen.address : state.addresses.join(", "));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  if (!saved) return null;
  const seen = saved.unrecognised;

  async function save() {
    setSaving(true);
    try {
      const next = await putProxySettings(kind, kind === "none" ? [] : address.split(","));
      setSaved(next);
      setKind(next.kind);
      setAddress(next.addresses.join(", "));
      onStatus({ type: "ok", message: "Saved the proxy." });
    } catch (error) {
      onStatus({
        type: "error",
        message: (error as { message?: string })?.message || "Couldn’t save the proxy.",
      });
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="olp-row" id="proxy" data-testid="household-proxy">
      <div className="olp-row-copy">
        <label className="olp-row-title" htmlFor="proxy-kind">
          In front of Projectionist
        </label>
        <p className="olp-row-desc" data-testid="proxy-note">
          {saved.from_env
            ? "Set in the container’s environment."
            : seen
              ? seen.shared
                ? `Visitors are arriving through ${seen.address}, Docker’s own address. Devices at home use it too, and once you save, one could dodge the sign-in limits.`
                : `Visitors are arriving through ${seen.address}. Save only if that’s your proxy.`
              : "Lets sign-in limits tell people behind a proxy apart."}
        </p>
      </div>
      <div className="olp-away-control">
        <select
          id="proxy-kind"
          className="olp-sel"
          data-testid="proxy-kind"
          value={kind}
          disabled={saved.from_env}
          onChange={(event) => setKind(event.target.value as ProxyKind)}
        >
          {KINDS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        {kind !== "none" ? (
          <input
            type="text"
            aria-label="Proxy address"
            data-testid="proxy-address"
            className="olp-inp olp-inp-mono"
            value={address}
            placeholder="172.18.0.5"
            autoComplete="off"
            spellCheck={false}
            disabled={saved.from_env}
            onChange={(event) => setAddress(event.target.value)}
          />
        ) : null}
        {!saved.from_env ? (
          <button
            type="button"
            className="ghost"
            data-testid="proxy-save"
            disabled={saving}
            onClick={() => void save()}
          >
            {saving ? "Saving…" : "Save"}
          </button>
        ) : null}
      </div>
    </div>
  );
}
