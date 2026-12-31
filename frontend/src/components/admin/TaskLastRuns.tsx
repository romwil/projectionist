import { useState } from "react";
import { formatTaskLogRunLine, groupTaskLogByTask } from "../../lib/ownerTools";
import { EmptyState } from "../states";

type TaskLastRunsProps = {
  taskName: string;
  events: Array<Record<string, unknown>>;
};

export default function TaskLastRuns({ taskName, events }: TaskLastRunsProps) {
  const [open, setOpen] = useState(false);
  const grouped = groupTaskLogByTask(events);
  const rows = grouped[taskName] || [];

  return (
    <div data-testid={`task-last-runs-${taskName}`}>
      <button
        type="button"
        className="owner-task-runs-toggle"
        data-testid={`task-last-runs-toggle-${taskName}`}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span>Last runs</span>
        <span>{open ? "Collapse" : "Expand"}</span>
      </button>
      {open ? (
        rows.length ? (
          <ul className="owner-task-runs" data-testid={`task-last-runs-list-${taskName}`}>
            {rows.slice(-12).map((event) => (
              <li key={`${event.seq}-${event.ts}`}>{formatTaskLogRunLine(event)}</li>
            ))}
          </ul>
        ) : (
          <EmptyState
            isOwner
            title="No runs in the log yet"
            body="After this task runs, the last lines from the scheduled-task log appear here."
            testId={`task-last-runs-none-${taskName}`}
          />
        )
      ) : null}
    </div>
  );
}
