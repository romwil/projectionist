import { Link } from "react-router-dom";
import BrandLamp from "./BrandLamp";
import { agentPulseTitle, projectionistBrandAriaLabel } from "../lib/agentPulse.js";

type BrandMarkProps = {
  pulse: string;
  statusLabel: string;
};

/**
 * The Projectionist mark: the booth projector (design/specs/brand.md). The
 * lamp breathes while the curator works and turns red on an error.
 */
function BrandMark({ pulse, statusLabel }: BrandMarkProps) {
  return (
    <span
      className={`brand-mark projectionist-brand-lamp agent-pulse-lamp ${pulse}`}
      title={statusLabel}
      aria-hidden="true"
      data-testid="projectionist-brand-lamp"
    >
      <BrandLamp pulse={pulse} />
    </span>
  );
}

type ProjectionistBrandProps = {
  pulse?: string;
  chatError?: string;
  homeTo?: string;
};

export default function ProjectionistBrand({
  pulse = "idle",
  chatError = "",
  homeTo = "/",
}: ProjectionistBrandProps) {
  const statusLabel = agentPulseTitle(pulse, chatError);
  const ariaLabel = projectionistBrandAriaLabel(pulse, chatError);

  return (
    <Link
      to={homeTo}
      className="projectionist-brand shell-brand"
      aria-label={ariaLabel}
      data-testid="projectionist-brand"
    >
      <BrandMark pulse={pulse} statusLabel={statusLabel} />
      <h1 className="projectionist-brand-wordmark">Projectionist</h1>
    </Link>
  );
}
