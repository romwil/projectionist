import { useEffect, useState } from "react";
import { deleteTmdbData, getTmdbData, type TmdbData } from "../../api/client";
import { useConfirmModal } from "../../hooks/useConfirmModal";
import { tmdbDataLines, tmdbDataSummary } from "../../lib/tmdbData";
import { PartError } from "../states";
import ActionError from "../states/ActionError";

/** What older versions kept from TMDB. Hidden in a household that never had any. */
export default function TmdbDataCard() {
  const { confirm, modal } = useConfirmModal();
  const [data, setData] = useState<TmdbData | null>(null);
  const [failed, setFailed] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [deleteError, setDeleteError] = useState("");

  async function load() {
    setFailed("");
    try {
      setData(await getTmdbData());
    } catch (error) {
      setFailed((error as { message?: string }).message || "This list did not load.");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function remove() {
    if (!data) return;
    const ok = await confirm({
      title: "Delete older TMDB data?",
      body: `${tmdbDataLines(data).join(". ")}. This can't be undone. Your files, watch history, ratings, lists and chats stay.`,
      confirmLabel: "Delete it",
      danger: true,
    });
    if (!ok) return;
    setBusy(true);
    setDeleteError("");
    try {
      const result = await deleteTmdbData();
      setData({ ...data, needs_owner: result.needs_owner });
      setNote(
        result.started
          ? "Deleting now. It can take a few minutes."
          : "Agreed. It runs with the next daily clean-up.",
      );
    } catch (error) {
      setDeleteError((error as { message?: string }).message || "Nothing was deleted.");
    } finally {
      setBusy(false);
    }
  }

  if (!failed && !data?.since) return null;
  const lines = data ? tmdbDataLines(data) : [];
  return (
    <section className="owner-tool-card" id="health-tmdb-data" data-testid="health-tmdb-data">
      <h2>Older TMDB data</h2>
      {failed ? (
        <PartError cause={failed} onRetry={() => void load()} isOwner testId="health-tmdb-data-fail" />
      ) : null}
      {data ? (
        <p className="owner-tool-lead" data-testid="health-tmdb-data-summary">
          {tmdbDataSummary(data)}
        </p>
      ) : null}
      {lines.length ? (
        <ul className="owner-ledger-lines" data-testid="health-tmdb-data-lines">
          {lines.map((line) => (
            <li key={line} className="owner-ledger-line">
              {line}
            </li>
          ))}
        </ul>
      ) : null}
      {data?.needs_owner ? (
        <div className="owner-rail-actions">
          <button
            type="button"
            className="ghost"
            data-testid="health-tmdb-data-delete"
            disabled={busy}
            onClick={() => void remove()}
          >
            {busy ? "Starting…" : "Delete it"}
          </button>
        </div>
      ) : null}
      {note ? (
        <p className="owner-tool-lead" data-testid="health-tmdb-data-note">
          {note}
        </p>
      ) : null}
      {deleteError ? <ActionError message={deleteError} testId="health-tmdb-data-delete-fail" /> : null}
      {modal}
    </section>
  );
}
