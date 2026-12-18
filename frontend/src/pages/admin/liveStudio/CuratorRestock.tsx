import { useCallback, useEffect, useState } from "react";
import {
  applyStudioSuggestion,
  askStudioRestock,
  dismissStudioSuggestion,
  getStudioCurator,
  patchStudioChannel,
  type StudioCuratorState,
  type StudioRestockMode,
  type StudioSuggestion,
} from "../../../api/liveStudio";
import { toast } from "../../../lib/toast";
import { useStudio } from "./studioContext";

const MODES: { id: StudioRestockMode; label: string }[] = [
  { id: "off", label: "Off" },
  { id: "suggest", label: "Suggest" },
  { id: "auto", label: "Add them" },
];

const MODE_HINT: Record<StudioRestockMode, string> = {
  off: "The curator only restocks when you ask.",
  suggest: "When the channel runs thin, the curator suggests titles in your bell.",
  auto: "When the channel runs thin, the curator adds titles and tells you in your bell.",
};

/** Live Studio phase 3 · Pool: the Curator restocks the channel from the library, within its intent. */
export default function CuratorRestock() {
  const { channel, reload } = useStudio();
  const [state, setState] = useState<StudioCuratorState | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const next = await getStudioCurator(channel.id);
      setState(next);
      setChosen(new Set((next.restock?.picks || []).map((p) => p.rating_key)));
    } catch {
      setState(null);
    }
  }, [channel.id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    try {
      await fn();
    } catch (err) {
      toast({ text: err instanceof Error ? err.message : "That didn’t work.", tone: "error" });
    } finally {
      setBusy(false);
    }
  }

  const setMode = (mode: StudioRestockMode) =>
    run(async () => {
      await patchStudioChannel(channel.id, { rules: { restock: mode } });
      await reload();
      await load();
    });

  const ask = () =>
    run(async () => {
      const out = await askStudioRestock(channel.id);
      if (!out.restock) toast({ text: out.message || "Nothing new fits this channel." });
      await load();
    });

  const apply = (suggestion: StudioSuggestion) =>
    run(async () => {
      const out = await applyStudioSuggestion(suggestion.id, [...chosen]);
      toast({
        text: `Added ${out.added} ${out.added === 1 ? "title" : "titles"} to Curator restock. The programme rebuilds.`,
        tone: "success",
      });
      await reload();
      await load();
    });

  const dismiss = (suggestion: StudioSuggestion) =>
    run(async () => {
      await dismissStudioSuggestion(suggestion.id);
      await load();
    });

  if (!state) return null;
  const mode = state.restock_mode;
  const latest = state.restock;
  const pending = latest?.status === "pending" ? latest : null;

  return (
    <section className="lsp-rules lsc" aria-labelledby="lsc-h" data-testid="lsc-restock">
      <div className="lsp-rules-h">
        <h3 id="lsc-h" className="lst-h3">
          Curator restock
        </h3>
        <span className="lst-mut">{MODE_HINT[mode]}</span>
      </div>
      <div className="lsc-row">
        <div className="lsp-seg lsp-seg--inline" role="radiogroup" aria-label="Curator restock">
          {MODES.map((m) => (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={mode === m.id}
              className={mode === m.id ? "is-on" : ""}
              disabled={busy}
              data-testid={`lsc-mode-${m.id}`}
              onClick={() => mode !== m.id && void setMode(m.id)}
            >
              {m.label}
            </button>
          ))}
        </div>
        {state.runs_thin ? (
          <span className="kit-pill kit-pill--warn" data-testid="lsc-thin">
            {channel.name} {state.runs_thin}
          </span>
        ) : null}
        <button
          type="button"
          className="btn btn-secondary btn-sm lsc-ask"
          disabled={busy}
          data-testid="lsc-ask"
          onClick={() => void ask()}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            auto_awesome
          </span>
          {busy ? "Asking…" : "Ask the curator now"}
        </button>
      </div>

      {pending ? (
        <div className="lsc-pending" data-testid="lsc-pending">
          <p className="lst-mut">
            {pending.picked_by === "genres"
              ? "No curator is set up, so these share the channel’s genres."
              : "The curator suggests:"}
          </p>
          <ul className="lsc-picks">
            {(pending.picks || []).map((pick) => (
              <li key={pick.rating_key}>
                <label>
                  <input
                    type="checkbox"
                    checked={chosen.has(pick.rating_key)}
                    data-testid={`lsc-pick-${pick.rating_key}`}
                    onChange={(e) => {
                      const next = new Set(chosen);
                      if (e.target.checked) next.add(pick.rating_key);
                      else next.delete(pick.rating_key);
                      setChosen(next);
                    }}
                  />
                  <span>
                    <b>{pick.title}</b>
                    {pick.year ? <span className="lst-mut"> ({pick.year})</span> : null}
                    <span className="lsc-why">{pick.why}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="lsc-actions">
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={busy || chosen.size === 0}
              data-testid="lsc-apply"
              onClick={() => void apply(pending)}
            >
              Add {chosen.size} to the pool
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={busy}
              data-testid="lsc-dismiss"
              onClick={() => void dismiss(pending)}
            >
              Not now
            </button>
          </div>
        </div>
      ) : latest?.status === "applied" ? (
        <p className="lst-mut lsc-last" data-testid="lsc-last">
          Last restock added {(latest.picks || []).length} titles to Curator restock.
        </p>
      ) : null}
    </section>
  );
}
