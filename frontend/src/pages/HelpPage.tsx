import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { getHealth } from "../api/client";
import { useShortcutsDialog } from "../components/ShortcutsDialogProvider";
import ShortcutsTable from "../components/ShortcutsTable";
import AppShell from "../layouts/AppShell";
import { ROUTES } from "../lib/backNav.js";
import { targetIdFromHash } from "../lib/helpAnchors.js";

const GITHUB_URL = "https://github.com/romwil/projectionist";
const LICENSE_URL = `${GITHUB_URL}/blob/main/LICENSE`;
const DOCS_URL = `${GITHUB_URL}/tree/main/docs`;

export type HelpSectionId =
  | "getting-started"
  | "keyboard-shortcuts"
  | "watching-together"
  | "live-channels"
  | "your-curator"
  | "privacy-and-your-data"
  | "about";

type HelpSectionDef = {
  id: HelpSectionId;
  label: string;
};

const HELP_SECTIONS: readonly HelpSectionDef[] = [
  { id: "getting-started", label: "Getting started" },
  { id: "keyboard-shortcuts", label: "Keyboard shortcuts" },
  { id: "watching-together", label: "Watching together" },
  { id: "live-channels", label: "Live channels" },
  { id: "your-curator", label: "Your curator" },
  { id: "privacy-and-your-data", label: "Privacy & your data" },
  { id: "about", label: "About Projectionist" },
];

const SECTION_IDS = new Set<string>(HELP_SECTIONS.map((section) => section.id));

/** Map legacy deep-link anchors from HelpHint onto the closest Help section. */
const LEGACY_ANCHOR_MAP: Record<string, HelpSectionId> = {
  "start-here": "getting-started",
  chat: "your-curator",
  "related-titles": "your-curator",
  "why-on-posters": "your-curator",
  "what-knowledge-coverage-means": "your-curator",
  "coverage-over-time": "your-curator",
  "title-detail--plot-knowledge": "your-curator",
  "using-the-live-guide": "live-channels",
  "living-room": "watching-together",
  "for-owners--curation--scheduler": "getting-started",
  "owner-recovery": "privacy-and-your-data",
};

function resolveHelpSection(hash: string): HelpSectionId | null {
  const raw = targetIdFromHash(hash).toLowerCase();
  if (!raw) return null;
  if (SECTION_IDS.has(raw)) return raw as HelpSectionId;
  return LEGACY_ANCHOR_MAP[raw] ?? null;
}

type HealthPayload = {
  version?: string;
};

/**
 * Help & shortcuts (`/help`) — built to `design/boards/more/help-shortcuts.html`
 * and `design/specs/lists-and-more.md`.
 *
 * The Keyboard shortcuts section renders directly from `shortcutsKeymap.ts`
 * via `ShortcutsTable` so it stays in lockstep with Watch and the global `?` dialog.
 */
export default function HelpPage() {
  const { hash } = useLocation();
  const { openShortcutsDialog } = useShortcutsDialog();
  const [version, setVersion] = useState("");
  const [activeId, setActiveId] = useState<HelpSectionId>(
    () => resolveHelpSection(hash) ?? "getting-started",
  );

  useEffect(() => {
    let active = true;
    getHealth()
      .then((data: HealthPayload) => {
        if (active) setVersion(String(data?.version || "").trim());
      })
      .catch(() => {
        if (active) setVersion("");
      });
    return () => {
      active = false;
    };
  }, []);

  // Follow URL hash changes and scroll the matching section into view.
  useEffect(() => {
    const target = resolveHelpSection(hash);
    if (!target) return undefined;
    setActiveId(target);
    let raf = 0;
    raf = requestAnimationFrame(() => {
      const el = typeof document !== "undefined" ? document.getElementById(target) : null;
      if (el) el.scrollIntoView({ block: "start" });
    });
    return () => cancelAnimationFrame(raf);
  }, [hash]);

  // Keep the left contents highlight synced as the reader scrolls down the page.
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return undefined;
    const elements = HELP_SECTIONS.map((s) => document.getElementById(s.id)).filter(
      (el): el is HTMLElement => Boolean(el),
    );
    if (!elements.length) return undefined;

    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((entry) => entry.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible[0]?.target?.id && SECTION_IDS.has(visible[0].target.id)) {
          setActiveId(visible[0].target.id as HelpSectionId);
        }
      },
      { rootMargin: "-96px 0px -65% 0px", threshold: 0 },
    );

    elements.forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, []);

  function handleTocClick(sectionId: HelpSectionId) {
    setActiveId(sectionId);
    const el = typeof document !== "undefined" ? document.getElementById(sectionId) : null;
    if (el) el.scrollIntoView({ block: "start" });
  }

  return (
    <AppShell
      className="app-root hp-shell"
      testId="help-page"
      requireAuth={false}
      variant="topbar"
      leading={
        <Link to="/" className="hp-public-brand">
          Projectionist
        </Link>
      }
    >
      <main id="main" tabIndex={-1} className="hp-page">
        <div className="hp-layout">
          <aside className="hp-toc-col" aria-label="Help navigation">
            <div className="hp-eyebrow">Help</div>
            <nav className="hp-toc" aria-label="Help contents" data-testid="help-toc">
              {HELP_SECTIONS.map((section) => {
                const isActive = activeId === section.id;
                return (
                  <a
                    key={section.id}
                    href={`#${section.id}`}
                    className={isActive ? "hp-toc-link hp-toc-link--active" : "hp-toc-link"}
                    aria-current={isActive ? "location" : undefined}
                    data-testid={`help-toc-${section.id}`}
                    onClick={() => handleTocClick(section.id)}
                  >
                    {section.label}
                  </a>
                );
              })}
            </nav>

            <div className="hp-meta" data-testid="help-meta">
              <div data-testid="help-meta-version">
                {version ? `Projectionist ${version}` : "Projectionist"}
              </div>
              <div>Free software (AGPL-3.0)</div>
              <div className="hp-meta-links">
                <a href={GITHUB_URL} target="_blank" rel="noreferrer">
                  Source
                </a>
                <span aria-hidden="true"> · </span>
                <Link to="/about#license">Licences</Link>
              </div>
            </div>
          </aside>

          <article className="hp-article" data-testid="help-content">
            <header className="hp-header">
              <h1 className="hp-h1">Help &amp; shortcuts</h1>
              <p className="hp-lede">
                Plain-language guidance for watching, searching, and exploring your household
                library. Press <kbd className="hp-kbd">?</kbd> anywhere to open the keyboard
                shortcuts sheet.
              </p>
              <div className="hp-header-actions">
                <button
                  type="button"
                  className="hp-action-btn"
                  data-testid="help-open-shortcuts-dialog"
                  onClick={openShortcutsDialog}
                >
                  Open shortcuts dialog
                </button>
              </div>
            </header>

            <section
              id="getting-started"
              className="hp-section"
              aria-labelledby="help-heading-getting-started"
              data-testid="help-section-getting-started"
            >
              <h2 id="help-heading-getting-started">Getting started</h2>
              <p>
                Projectionist brings your personal media library together in one quiet place. Start
                on <Link to={ROUTES.explore}>Explore</Link> for tonight&apos;s picks, continue
                watching rows, and mood shelves built around what you own.
              </p>
              <p>
                Use <Link to={ROUTES.library}>Library</Link> to browse your full catalogue, keep a
                personal Watchlist, or build shared lists. Press <kbd className="hp-kbd">/</kbd> or{" "}
                <kbd className="hp-kbd">⌘ / Ctrl + K</kbd> from any page to jump straight to{" "}
                <Link to={ROUTES.search}>Search</Link>.
              </p>
              <p>
                Open any movie or show to check cast, runtime, subtitles, and curator notes, then
                press <strong>Play</strong> to watch right in your browser or hand playback off to
                a connected room.
              </p>
            </section>

            <section
              id="keyboard-shortcuts"
              className="hp-section"
              aria-labelledby="help-heading-keyboard-shortcuts"
              data-testid="help-section-keyboard-shortcuts"
            >
              <h2 id="help-heading-keyboard-shortcuts">Keyboard shortcuts</h2>
              <p>
                These work while something is playing or as you move around the app. Press{" "}
                <kbd className="hp-kbd">?</kbd> anywhere to see them in a dialog without leaving
                what you&apos;re doing.
              </p>
              <ShortcutsTable headingLevel="h3" testIdPrefix="help-shortcuts" />
            </section>

            <section
              id="watching-together"
              className="hp-section"
              aria-labelledby="help-heading-watching-together"
              data-testid="help-section-watching-together"
            >
              <h2 id="help-heading-watching-together">Watching together</h2>
              <p>
                Each member of your household gets their own profile with separate Continue
                Watching, ratings, watchlists, and curator memory. Nobody else&apos;s half-watched
                episode clutters your home screen.
              </p>
              <p>
                Household owners can invite new members, create Youth profiles with age-filtered
                browsing, and send household notices from <Link to={ROUTES.admin}>Admin</Link>.
                To sign in a living-room TV or second screen, open{" "}
                <Link to="/link">Sign in another device</Link> or manage connected screens in{" "}
                <Link to="/settings/rooms">Settings → Rooms</Link>.
              </p>
            </section>

            <section
              id="live-channels"
              className="hp-section"
              aria-labelledby="help-heading-live-channels"
              data-testid="help-section-live-channels"
            >
              <h2 id="help-heading-live-channels">Live channels</h2>
              <p>
                <Link to={ROUTES.live}>Live</Link> turns your library into scheduled channels you
                can drop into at any hour — no decision fatigue, just tune and watch.
              </p>
              <p>
                Move through the grid with the arrow keys, press <kbd className="hp-kbd">I</kbd> to
                inspect a program without changing the channel, or press{" "}
                <kbd className="hp-kbd">Enter</kbd> to tune right in. While watching live, press{" "}
                <kbd className="hp-kbd">G</kbd> to bring the guide back up or{" "}
                <kbd className="hp-kbd">↑</kbd> / <kbd className="hp-kbd">↓</kbd> to flip channels.
              </p>
            </section>

            <section
              id="your-curator"
              className="hp-section"
              aria-labelledby="help-heading-your-curator"
              data-testid="help-section-your-curator"
            >
              <h2 id="help-heading-your-curator">Your curator</h2>
              <p>
                Your curator knows what is actually in your library and learns from the titles you
                rate, skip, and ask about. Open <strong>Ask the curator</strong> from the top bar
                on any screen to talk through a pick without leaving the page, or open full-page{" "}
                <Link to={ROUTES.chat}>Chat</Link> for longer conversations.
              </p>
              <p>
                Want a different tone for notes, picks, and your Sunday letter? Switch voices any
                time in <Link to="/settings/curator">Settings → Your curator</Link>.
              </p>
            </section>

            <section
              id="privacy-and-your-data"
              className="hp-section"
              aria-labelledby="help-heading-privacy-and-your-data"
              data-testid="help-section-privacy-and-your-data"
            >
              <h2 id="help-heading-privacy-and-your-data">Privacy &amp; your data</h2>
              <p>
                Projectionist runs on your own hardware. Your watch history, ratings, lists, and
                curator notes stay in your household database, separated per profile. Nothing is
                sent to a third party unless your server owner explicitly connects an external
                provider such as TMDB, OpenSubtitles, or an LLM.
              </p>
              <p>
                Read the full breakdown in{" "}
                <Link to={ROUTES.privacy}>Privacy &amp; data use</Link>, or review and export your
                own records under <Link to="/settings/privacy">Settings → My data</Link>.
              </p>
            </section>

            <section
              id="about"
              className="hp-section"
              aria-labelledby="help-heading-about"
              data-testid="help-section-about"
            >
              <h2 id="help-heading-about">About Projectionist</h2>
              <p>
                Projectionist is self-hosted household cinema software — built for people who care
                about their own library.
              </p>
              <dl className="hp-about-facts">
                <div className="hp-about-fact">
                  <dt>Server version</dt>
                  <dd data-testid="help-about-version">
                    {version ? `Projectionist ${version}` : "Projectionist"}
                  </dd>
                </div>
                <div className="hp-about-fact">
                  <dt>Licence</dt>
                  <dd data-testid="help-about-license">
                    GNU Affero General Public License v3.0 (AGPL-3.0-only)
                  </dd>
                </div>
              </dl>
              <div className="hp-about-links">
                <a href={GITHUB_URL} target="_blank" rel="noreferrer">
                  Source on GitHub
                  <span className="material-symbols-outlined" aria-hidden="true">
                    open_in_new
                  </span>
                </a>
                <a href={LICENSE_URL} target="_blank" rel="noreferrer">
                  AGPL-3.0 licence
                  <span className="material-symbols-outlined" aria-hidden="true">
                    open_in_new
                  </span>
                </a>
                <a href={DOCS_URL} target="_blank" rel="noreferrer">
                  Documentation
                  <span className="material-symbols-outlined" aria-hidden="true">
                    open_in_new
                  </span>
                </a>
                <Link to="/about#release-notes">Release notes</Link>
              </div>
            </section>
          </article>
        </div>
      </main>
    </AppShell>
  );
}
