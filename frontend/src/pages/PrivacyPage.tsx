import { useEffect, type ReactElement, type ReactNode } from "react";
import { Link, useLocation } from "react-router-dom";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import privacyMarkdown from "@docs/PRIVACY.md?raw";
import PublicPageBack from "../components/PublicPageBack";
import AppShell from "../layouts/AppShell";
import { slugify, targetIdFromHash } from "../lib/helpAnchors.js";

const GITHUB_DOCS_BASE = "https://github.com/romwil/projectionist/tree/main/docs";

/** In-app routes that should use React Router navigation. */
const IN_APP_ROUTES = new Set(["/privacy", "/about", "/help", "/settings", "/login", "/admin"]);

/** Stable ids for in-page jump links / e2e (must match docs/PRIVACY.md anchors). */
const HEADING_ANCHORS = {
  "from the household member": "household-members",
  "from the server owner": "server-owners",
  "mcp (model context protocol)": "mcp",
  "exposure matrices": "exposure-matrices",
  "we do not": "we-do-not",
};

function headingText(children: ReactNode): string {
  if (typeof children === "string" || typeof children === "number") return String(children);
  if (Array.isArray(children)) return children.map(headingText).join("");
  if (children && typeof children === "object" && "props" in children) {
    return headingText((children as ReactElement<{ children?: ReactNode }>).props.children);
  }
  return "";
}

function headingId(children: ReactNode) {
  const text = headingText(children).trim().toLowerCase();
  for (const [prefix, id] of Object.entries(HEADING_ANCHORS)) {
    if (text.startsWith(prefix)) return id;
  }
  return undefined;
}

/**
 * Rewrite relative .md links from PRIVACY.md so they work inside the SPA:
 *  - anchor-only (#foo) → kept as-is
 *  - absolute http(s) → kept, opened in new tab
 *  - in-app routes (/privacy, /about, …) → React Router <Link>
 *  - wiki/*.md → GitHub docs wiki URL
 *  - *.md → GitHub docs URL
 *  - anything else → GitHub docs URL (best-effort)
 */
type MarkdownLinkProps = {
  href?: string;
  children?: ReactNode;
};

function MarkdownLink({ href, children }: MarkdownLinkProps) {
  if (!href) return <span>{children}</span>;

  if (href.startsWith("#")) return <a href={href}>{children}</a>;

  if (/^https?:\/\//.test(href)) {
    return (
      <a href={href} target="_blank" rel="noreferrer">
        {children}
      </a>
    );
  }

  const pathOnly = href.split("#")[0].replace(/\/$/, "") || href;
  if (IN_APP_ROUTES.has(href) || IN_APP_ROUTES.has(pathOnly)) {
    return <Link to={href}>{children}</Link>;
  }

  // Relative .md link — rewrite to the GitHub docs tree
  if (href.startsWith("wiki/")) {
    const githubUrl = `${GITHUB_DOCS_BASE}/${href}`;
    return (
      <a href={githubUrl} target="_blank" rel="noreferrer">
        {children}
      </a>
    );
  }

  if (href.endsWith(".md") || href.includes(".md#")) {
    const githubUrl = `${GITHUB_DOCS_BASE}/${href}`;
    return (
      <a href={githubUrl} target="_blank" rel="noreferrer">
        {children}
      </a>
    );
  }

  // Fallback: treat unknown relative links as docs paths on GitHub
  const githubUrl = `${GITHUB_DOCS_BASE}/${href}`;
  return (
    <a href={githubUrl} target="_blank" rel="noreferrer">
      {children}
    </a>
  );
}

const markdownComponents: Components = {
  h2: ({ children, ...props }) => {
    const id = headingId(children);
    return (
      <h2 id={id} {...props}>
        {children}
      </h2>
    );
  },
  h3: ({ children, ...props }) => (
    <h3 id={slugify(headingText(children)) || undefined} {...props}>
      {children}
    </h3>
  ),
  table: ({ children }) => (
    // A wide table scrolls in its frame, so the keyboard has to be able to reach it (WCAG 2.1.1).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
    <div className="privacy-table-wrap" tabIndex={0} role="group" aria-label="Table">
      <table>{children}</table>
    </div>
  ),
  a: MarkdownLink,
};

/**
 * Public privacy disclosure — content from docs/PRIVACY.md (vite @docs alias).
 */
export default function PrivacyPage() {
  const markdown = typeof privacyMarkdown === "string" && privacyMarkdown.trim() ? privacyMarkdown : "";
  const { hash } = useLocation();

  useEffect(() => {
    const id = targetIdFromHash(hash);
    if (!id) return undefined;
    const timer = setTimeout(() => {
      document.getElementById(id)?.scrollIntoView({ block: "start" });
    }, 50);
    return () => clearTimeout(timer);
  }, [hash]);

  return (
    <AppShell
      className="app-root explore-page privacy-page"
      testId="privacy-page"
      requireAuth={false}
      title="Privacy"
      eyebrow="How Projectionist handles your data"
      actions={<PublicPageBack testId="privacy-back" />}
    >
      <main className="explore-main privacy-main">
        <nav className="privacy-jump-nav help-jump-nav" aria-label="Privacy shortcuts">
          <a href="#household-members">Household</a>
          <a href="#server-owners">Owners</a>
          <a href="#mcp">MCP</a>
          <Link to="/help">Help</Link>
          <Link to="/about">About</Link>
          <Link to="/login">Login</Link>
        </nav>
        <article className="privacy-article privacy-prose" data-testid="privacy-content" data-source="docs">
          {markdown ? (
            <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents} skipHtml>
              {markdown}
            </ReactMarkdown>
          ) : (
            <p className="status status-secondary">Privacy disclosure is unavailable.</p>
          )}
        </article>
      </main>
    </AppShell>
  );
}
