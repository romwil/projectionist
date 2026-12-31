import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { deleteMyMemoryNote, listMyMemoryNotes } from "../../api/client";
import Button from "../../components/Button";
import SettingsPanel from "../../components/settings/SettingsPanel";
import { EmptyState, PartError, Skeleton } from "../../components/states";
import { noteKindLabel, type MemoryNote } from "../../lib/myData";

function errorText(error: unknown, fallback: string) {
  return error instanceof Error && error.message ? error.message : fallback;
}

/** Notes the curator keeps, shown on Your curator. */
export default function CuratorMemoryPanel() {
  const [notes, setNotes] = useState<MemoryNote[] | null>(null);
  const [notesError, setNotesError] = useState("");
  const [deletingNote, setDeletingNote] = useState("");

  function loadNotes() {
    return listMyMemoryNotes()
      .then((data) => {
        setNotesError("");
        setNotes(data?.notes || []);
      })
      .catch((error: unknown) => {
        setNotes([]);
        setNotesError(errorText(error, "Could not load your notes."));
      });
  }

  useEffect(() => {
    void loadNotes();
  }, []);

  async function removeNote(noteId: string) {
    setDeletingNote(noteId);
    setNotesError("");
    try {
      await deleteMyMemoryNote(noteId);
      setNotes((prev) => (prev || []).filter((note) => note.id !== noteId));
    } catch (error: unknown) {
      setNotesError(errorText(error, "Could not delete that note."));
    } finally {
      setDeletingNote("");
    }
  }

  return (
    <SettingsPanel
      title="What the curator remembers"
      lead="Notes the curator keeps so it knows you. Deleting one removes it for good."
      testId="my-data-notes"
    >
      {notes === null ? (
        <Skeleton kind="row" count={2} testId="my-data-notes-loading" label="Loading notes" />
      ) : null}
      {notes && notes.length === 0 && !notesError ? (
        <EmptyState
          title="No notes yet"
          body="The curator isn't keeping any notes about you."
          testId="my-data-notes-empty"
        />
      ) : null}
      {notes && notes.length > 0 ? (
        <ul className="my-data-notes" aria-label="Memory notes">
          {notes.map((note) => (
            <li key={note.id} className="my-data-note" data-testid="my-data-note">
              <div>
                <p className="eyebrow">{noteKindLabel(note.kind)}</p>
                <p>{note.text}</p>
              </div>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => removeNote(note.id)}
                disabled={deletingNote === note.id}
                aria-label={`Delete note: ${note.text || noteKindLabel(note.kind)}`}
              >
                {deletingNote === note.id ? "Deleting…" : "Delete"}
              </Button>
            </li>
          ))}
        </ul>
      ) : null}
      {notesError ? (
        <PartError cause={notesError} onRetry={() => void loadNotes()} testId="my-data-notes-failed" />
      ) : null}
      <p className="field-help">
        Privacy & data still lists what the owner can see.{" "}
        <Link to="/settings/privacy">Open Privacy & data</Link>
      </p>
    </SettingsPanel>
  );
}
