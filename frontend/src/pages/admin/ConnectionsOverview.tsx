import { Link } from "react-router-dom";
import KitIcon from "../../components/kit/KitIcon";
import StatusPill from "../../components/kit/StatusPill";
import { buildConnectionCards } from "../../lib/connectionsOverview";

/**
 * Admin → Connections overview: one card per service with its status.
 * Manage / Add key opens the key form in a sheet.
 */
export default function ConnectionsOverview({
  settings,
  certifications,
  testResults,
  testing,
  runTest,
  onOpenSheet,
}: {
  settings: Record<string, any>;
  certifications: Record<string, any>;
  testResults: Record<string, any>;
  testing?: string | null;
  runTest: (service: string) => void;
  onOpenSheet: (sheet: string) => void;
}) {
  const cards = buildConnectionCards(settings, certifications, testResults);

  return (
    <div className="connections-overview" data-testid="connections-overview">
      {cards.map((card) => (
        <div key={card.id} className="connection-card" data-testid={`connection-card-${card.id}`}>
          <div className="connection-card-head">
            <span className="connection-card-logo" aria-hidden="true">
              <KitIcon name={card.icon} size={20} />
            </span>
            <b>{card.name}</b>
            <StatusPill tone={card.tone} testId={`connection-status-${card.id}`}>
              {card.status}
            </StatusPill>
          </div>
          {card.rows.map(([label, value]) => (
            <div key={label} className="connection-card-row">
              <span>{label}</span>
              <span>{value}</span>
            </div>
          ))}
          <div className="connection-card-actions">
            {card.actions.map((action) =>
              action.kind === "link" ? (
                <Link key={action.label} className="ghost" to={action.to}>
                  {action.label}
                </Link>
              ) : action.kind === "test" ? (
                <button
                  key={action.label}
                  type="button"
                  className="ghost"
                  disabled={testing === action.service}
                  data-testid={`connection-test-${action.service}`}
                  onClick={() => runTest(action.service)}
                >
                  {testing === action.service ? "Testing…" : action.label}
                </button>
              ) : (
                <button
                  key={action.label}
                  type="button"
                  className="ghost"
                  data-testid={`connection-open-${card.id}`}
                  onClick={() => onOpenSheet(action.sheet)}
                >
                  {action.label}
                </button>
              ),
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
