import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  createStudioChannel,
  draftStudioChannel,
  getStudioDraft,
  type StudioDraft,
} from "../../../api/liveStudio";
import { airingHeadline, clockAmPm, draftBlockLine, sourcePhrase } from "../../../lib/liveStudio";
import { toast } from "../../../lib/toast";
import { studioPath } from "./studioContext";

/**
 * Live Studio phase 3 · Ask the curator for a channel. One sentence → a draft channel (pool,
 * blocks, rules) with its first day previewed. Nothing is saved until the owner creates it.
 * `draftId` opens a draft the Curator already made in chat (kept an hour on the server).
 */
export default function CuratorDraftDialog({
  draftId,
  onClose,
}: {
  draftId?: string | null;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const dialog = useRef<HTMLDivElement | null>(null);
  const [sentence, setSentence] = useState("");
  const [draft, setDraft] = useState<StudioDraft | null>(null);
  const [busy, setBusy] = useState<"draft" | "create" | null>(draftId ? "draft" : null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    dialog.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!draftId) return;
    let live = true;
    getStudioDraft(draftId)
      .then((found) => {
        if (!live) return;
        setDraft(found);
        setSentence(found.sentence);
      })
      .catch(
        (err) => live && setError(err instanceof Error ? err.message : "That draft has expired."),
      )
      .finally(() => live && setBusy(null));
    return () => {
      live = false;
    };
  }, [draftId]);

  async function run() {
    const text = sentence.trim();
    if (text.length < 3) return;
    setBusy("draft");
    setError(null);
    try {
      setDraft(await draftStudioChannel(text));
    } catch (err) {
      setDraft(null);
      setError(err instanceof Error ? err.message : "The curator couldn’t draft that.");
    } finally {
      setBusy(null);
    }
  }

  async function create(onAir: boolean) {
    if (!draft) return;
    setBusy("create");
    try {
      const created = await createStudioChannel({ ...draft.channel, enabled: onAir });
      toast({
        text: onAir
          ? `${draft.channel.name} is on air.`
          : `${draft.channel.name} is saved off air. Switch it on when it looks right.`,
        tone: "success",
      });
      navigate(studioPath(created.id, "pool"));
    } catch (err) {
      toast({
        text: err instanceof Error ? err.message : "Couldn’t create the channel.",
        tone: "error",
      });
      setBusy(null);
    }
  }

  const sources = draft?.channel.sources || [];
  const blocks = draft?.channel.blocks || [];

  return (
    <div className="lsa-scrim" onClick={onClose}>
      <div
        className="lsa lsd"
        role="dialog"
        aria-modal="true"
        aria-labelledby="lsd-title"
        tabIndex={-1}
        ref={dialog}
        data-testid="lsd-draft"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="lsa-head">
          <h2 className="lsa-title" id="lsd-title">
            Ask the curator for a channel
          </h2>
          <button type="button" className="lsb-ibtn" aria-label="Close" onClick={onClose}>
            <span className="material-symbols-outlined" aria-hidden="true">
              close
            </span>
          </button>
        </div>
        <div className="lsa-body lsa-pad">
          <form
            className="lsd-ask"
            onSubmit={(e) => {
              e.preventDefault();
              void run();
            }}
          >
            <label className="lst-mut" htmlFor="lsd-sentence">
              Say what it plays and when
            </label>
            <textarea
              id="lsd-sentence"
              className="lst-inp lsd-sentence"
              rows={2}
              maxLength={500}
              placeholder="A Saturday-morning cartoon block, noir after 11, and a Friday movie"
              value={sentence}
              data-testid="lsd-sentence"
              onChange={(e) => setSentence(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void run();
                }
              }}
            />
            <button
              type="submit"
              className="btn btn-secondary btn-md"
              disabled={busy != null || sentence.trim().length < 3}
              data-testid="lsd-run"
            >
              <span className="material-symbols-outlined" aria-hidden="true">
                auto_awesome
              </span>
              {busy === "draft" ? "Drafting…" : draft ? "Draft again" : "Draft it"}
            </button>
          </form>

          {error ? (
            <p className="lsd-error" role="alert" data-testid="lsd-error">
              {error}
            </p>
          ) : null}

          {draft ? (
            <div className="lsd-result" data-testid="lsd-result">
              <div className="lsd-name">
                <b>{draft.channel.name}</b>
                <span className="kit-pill kit-pill--mut">Not saved yet</span>
              </div>
              {draft.summary ? <p className="lsd-summary">{draft.summary}</p> : null}
              {draft.warnings.length ? (
                <ul className="lsd-warnings" data-testid="lsd-warnings">
                  {draft.warnings.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              ) : null}

              <h3 className="lst-h3">Pool</h3>
              <ul className="lsd-list" data-testid="lsd-sources">
                {sources.map((s, i) => (
                  <li key={i}>
                    <span
                      className="lst-dot"
                      style={{ background: `var(--pj-src-${(i % 6) + 1})` }}
                    />
                    {sourcePhrase({ kind: s.kind, label: s.label || "" })}
                  </li>
                ))}
              </ul>

              <h3 className="lst-h3">Schedule</h3>
              <ul className="lsd-list" data-testid="lsd-blocks">
                {blocks.length ? (
                  blocks.map((b, i) => <li key={i}>{draftBlockLine(b, sources)}</li>)
                ) : (
                  <li className="lst-mut">All day from the whole pool</li>
                )}
              </ul>

              <h3 className="lst-h3">First day</h3>
              <ol className="lsd-airings" data-testid="lsd-airings">
                {draft.airings.slice(0, 8).map((a) => (
                  <li key={a.id}>
                    <span className="lst-mono lst-mut">{clockAmPm(a.starts_at_ms)}</span>
                    {airingHeadline(a)}
                  </li>
                ))}
                {draft.airings.length === 0 ? (
                  <li className="lst-mut">Nothing to air yet; add a source in the Studio.</li>
                ) : null}
              </ol>
            </div>
          ) : null}
        </div>
        <div className="lsa-foot">
          <span className="lsa-summary lst-mut">
            {draft?.source === "keywords" ? "Keyword match" : draft ? "Drafted by the curator" : ""}
          </span>
          <div className="lsa-foot-end">
            <button type="button" className="btn btn-ghost btn-md" onClick={onClose}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-md"
              disabled={!draft || busy != null}
              data-testid="lsd-create-off"
              onClick={() => void create(false)}
            >
              Save off air and tweak
            </button>
            <button
              type="button"
              className="btn btn-primary btn-md"
              disabled={!draft || busy != null}
              data-testid="lsd-create-on"
              onClick={() => void create(true)}
            >
              Put it on air
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
