import type { ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { adminMatch } from "../../lib/adminNav.js";

/** Crumb and status slot around each Admin sub-page. The page keeps its own H1. */
export default function AdminPageFrame({ children }: { children: ReactNode }) {
  const location = useLocation();
  const match = adminMatch(location.pathname);
  return (
    <div className="admin-page-frame" data-testid="admin-page-frame">
      {match ? (
        <p className="admin-page-crumb" data-testid="admin-page-crumb">
          {match.area.label}
          {match.page && match.page.id !== "home" ? ` · ${match.page.label}` : ""}
        </p>
      ) : null}
      <div className="admin-page-status" data-testid="admin-page-status" />
      {children}
    </div>
  );
}
