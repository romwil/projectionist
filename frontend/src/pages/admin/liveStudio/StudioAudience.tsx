import { useEffect, useState } from "react";
import { listUsers } from "../../../api/client";
import { patchStudioChannel } from "../../../api/liveStudio";
import { audienceIds, audienceLine, type HouseholdMember } from "../../../lib/liveStudio";
import { useStudio } from "./studioContext";

/**
 * Look & health · Who can watch (phase 4): everyone, or the members the owner chooses.
 * Owners always see every channel; youth members also need a youth-safe channel.
 * Built from the Between programmes card's parts (no board).
 */
export default function StudioAudience() {
  const { channel, save } = useStudio();
  const [members, setMembers] = useState<HouseholdMember[] | null>(null);
  const chosen = audienceIds(channel.rules);

  useEffect(() => {
    let live = true;
    listUsers()
      .then((res: { items?: HouseholdMember[] }) => {
        if (live) setMembers((res?.items || []).filter((u) => u.role !== "owner" && !u.disabled));
      })
      .catch(() => {
        if (live) setMembers([]);
      });
    return () => {
      live = false;
    };
  }, []);

  function saveIds(ids: string[] | null) {
    void save(() =>
      patchStudioChannel(channel.id, {
        rules: { audience: ids == null ? null : { user_ids: ids } },
      }),
    );
  }

  function toggle(id: string, on: boolean) {
    const current = chosen || [];
    saveIds(on ? [...new Set([...current, id])] : current.filter((u) => u !== id));
  }

  return (
    <section className="lsl-card" aria-labelledby="lsl-audience-h" data-testid="lsl-audience">
      <div className="lsl-card-h">
        <h3 className="lst-h3" id="lsl-audience-h">
          Who can watch
        </h3>
      </div>
      <div className="lsl-opt">
        <div className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="Who can watch">
          {(
            [
              ["everyone", "Everyone"],
              ["chosen", "Chosen members"],
            ] as const
          ).map(([id, label]) => {
            const on = id === "everyone" ? chosen == null : chosen != null;
            return (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={on}
                className={on ? "is-on" : ""}
                data-testid={`lsl-audience-${id}`}
                onClick={() => !on && saveIds(id === "everyone" ? null : [])}
              >
                {label}
              </button>
            );
          })}
        </div>
        <p className="lst-mut" data-testid="lsl-audience-line">
          {audienceLine(chosen, members || [])}
        </p>
        {chosen != null ? (
          <ul className="lsl-folders" data-testid="lsl-audience-members">
            {members == null ? (
              <li className="lst-mut">Loading the household…</li>
            ) : members.length === 0 ? (
              <li className="lst-mut">There are no members besides owners yet.</li>
            ) : (
              members.map((m) => {
                const blocked = Boolean(m.is_youth) && !channel.youth_safe;
                return (
                  <li key={m.id}>
                    <label className="lsl-check">
                      <input
                        type="checkbox"
                        checked={chosen.includes(m.id)}
                        disabled={blocked}
                        onChange={(e) => toggle(m.id, e.target.checked)}
                        data-testid={`lsl-audience-${m.id}`}
                      />
                      {m.display_name || "A member"}
                    </label>
                    {blocked ? (
                      <span className="lst-mono lst-mut3">needs a youth-safe channel</span>
                    ) : m.is_youth ? (
                      <span className="lst-mono lst-mut3">youth</span>
                    ) : null}
                  </li>
                );
              })
            )}
          </ul>
        ) : null}
      </div>
    </section>
  );
}
