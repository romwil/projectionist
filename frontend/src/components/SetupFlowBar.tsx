const FLOW = [
  { id: "unlock", label: "Unlock" },
  { id: "you", label: "You" },
  { id: "plex", label: "Plex server" },
  { id: "libraries", label: "Libraries" },
  { id: "curator", label: "Your curator" },
  { id: "invite", label: "Household" },
] as const;

export type SetupFlowId = (typeof FLOW)[number]["id"] | "done";

export default function SetupFlowBar({ current }: { current: SetupFlowId }) {
  const currentIndex =
    current === "done" ? FLOW.length : FLOW.findIndex((step) => step.id === current);
  return (
    <ol className="setup-flow-bar" data-testid="setup-flow-bar" aria-label="Setup progress">
      {FLOW.map((step, index) => {
        const filled = index < currentIndex || current === "done";
        const isCurrent = step.id === current;
        return (
          <li
            key={step.id}
            className={`setup-flow-seg${filled ? " is-filled" : ""}${isCurrent ? " is-current" : ""}`}
            aria-current={isCurrent ? "step" : undefined}
          >
            <span className="setup-flow-label">{step.label}</span>
          </li>
        );
      })}
    </ol>
  );
}
