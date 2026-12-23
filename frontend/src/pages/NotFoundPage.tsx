import { Link } from "react-router-dom";
import ProjectorIllustration from "../components/brand/ProjectorIllustration";
import AppShell from "../layouts/AppShell";

export default function NotFoundPage() {
  return (
    <AppShell className="app-root not-found-shell" requireAuth={false} variant="topbar">
      <main id="main" tabIndex={-1} className="not-found-page" data-testid="not-found-page">
        <div className="not-found-layout">
          <div className="not-found-art">
            <ProjectorIllustration width={420} />
          </div>
          <div className="not-found-copy">
            <p className="not-found-kicker">404 · nothing on this reel</p>
            <h1>This page isn&apos;t in the collection</h1>
            <p className="not-found-lede">
              The link might be old, or the title was removed from the library. Search for it, or
              head back to Explore.
            </p>
            <div className="not-found-actions">
              <Link to="/explore" className="not-found-btn not-found-btn--primary">
                Go to Explore
              </Link>
              <Link to="/search" className="not-found-btn not-found-btn--ghost">
                <span className="material-symbols-outlined" aria-hidden="true">
                  search
                </span>
                Search
              </Link>
            </div>
          </div>
        </div>
      </main>
    </AppShell>
  );
}
