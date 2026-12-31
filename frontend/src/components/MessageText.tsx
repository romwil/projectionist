import { useEffect, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import remarkGfm from "remark-gfm";
import {
  findFootnote,
  footnoteIdFromHref,
  footnoteSheetLabel,
  footnoteWalkKind,
  parseMarkdownFootnotes,
} from "../lib/chatFootnotes.js";
import { isAllowedMarkdownHref } from "../lib/markdownHref.js";
import { withRec } from "../lib/titleLinks.js";
import { linkifyKnownTitles, titleItemFromHref } from "../lib/titleDigIn.js";
import { isWatchTitleLinkHref } from "../lib/watchCurator";
import TitleDetailLink from "./TitleDetailLink";
import "./MessageText.css";

const markdownSanitizeSchema = {
  ...defaultSchema,
  protocols: {
    ...defaultSchema.protocols,
    href: ["http", "https"],
  },
};

export type TitleLinkMode = "default" | "new-tab" | "confirm";
export type ConfirmTitleLinkTarget = { href: string; label: string };

/** Props for MarkdownTitleLink. `any` = API/handler bags until Wave 4 client generics. */
type MarkdownTitleLinkProps = {
  rec?: string;
  href?: any;
  children?: React.ReactNode;
  titleLinkMode?: TitleLinkMode;
  onConfirmTitleLink?: (target: ConfirmTitleLinkTarget) => void;
};

function MarkdownTitleLink({
  href,
  children,
  titleLinkMode = "default",
  onConfirmTitleLink,
  rec = "",
}: MarkdownTitleLinkProps) {
  const rawHref = String(href || "").trim();
  const isTitleOrLibrary = isWatchTitleLinkHref(rawHref);
  const pickHref = withRec(rawHref, rec);
  if (isTitleOrLibrary && titleLinkMode === "new-tab") {
    return (
      <a
        href={pickHref}
        target="_blank"
        rel="noopener noreferrer"
        className="message-title-link"
        data-testid="message-title-link"
      >
        {children}
      </a>
    );
  }
  if (isTitleOrLibrary && titleLinkMode === "confirm") {
    return (
      <a
        href={pickHref}
        className="message-title-link"
        data-testid="message-title-link"
        onClick={(event) => {
          event.preventDefault();
          onConfirmTitleLink?.({
            href: pickHref,
            label: childText(children).trim() || "this title",
          });
        }}
      >
        {children}
      </a>
    );
  }
  const item = titleItemFromHref(href);
  if (item) {
    return (
      <TitleDetailLink item={item} rec={rec} className="message-title-link" data-testid="message-title-link">
        {children}
      </TitleDetailLink>
    );
  }
  if (!isAllowedMarkdownHref(href)) {
    return children;
  }
  if (/^https?:\/\//i.test(String(href || ""))) {
    return (
      <a href={href} target="_blank" rel="noreferrer">
        {children}
      </a>
    );
  }
  return <a href={href}>{children}</a>;
}

function isFootnoteRefLink(href: any, props: any) {
  if (props["data-footnote-backref"] != null) return false;
  if (props["data-footnote-ref"] != null) return true;
  return /(?:^|#)(?:user-content-)?fn(?:ref)?-/i.test(String(href || ""));
}

function childText(children: any): string {
  if (Array.isArray(children)) return children.map(childText).join("");
  if (children?.props?.children != null) return childText(children.props.children);
  return String(children ?? "");
}

/** Props for buildMarkdownComponents. `any` = API/handler bags until Wave 4 client generics. */
type buildMarkdownComponentsProps = {
  onOpenFootnote?: (...args: any[]) => void;
  rec?: string;
  titleLinkMode?: TitleLinkMode;
  onConfirmTitleLink?: (target: ConfirmTitleLinkTarget) => void;
};

/** Digits in a numbered list's highest number, so its numbers get enough room. */
function listNumberDigits(node: any, start: any): number {
  const items = (node?.children || []).filter((child: any) => child?.tagName === "li").length;
  return String((Number(start) || 1) + Math.max(items, 1) - 1).length;
}

function buildMarkdownComponents({
  onOpenFootnote,
  titleLinkMode = "default",
  onConfirmTitleLink,
  rec = "",
}: buildMarkdownComponentsProps) {
  return {
    ol: ({ node, children, start, ...props }: any) => {
      const digits = listNumberDigits(node, start);
      return (
        <ol {...props} start={start} style={digits > 1 ? { paddingLeft: `${digits + 1.5}ch` } : undefined}>
          {children}
        </ol>
      );
    },
    a: ({ href, children, ...props }: any) => {
      if (isFootnoteRefLink(href, props)) {
        const id = footnoteIdFromHref(href, childText(children));
        return (
          <button
            type="button"
            className="markdown-footnote-ref"
            data-testid="chat-footnote-ref"
            data-footnote-id={id}
            onClick={(event) => {
              event.preventDefault();
              onOpenFootnote?.(id);
            }}
          >
            {children}
          </button>
        );
      }
      return (
        <MarkdownTitleLink
          href={href}
          titleLinkMode={titleLinkMode}
          onConfirmTitleLink={onConfirmTitleLink}
          rec={rec}
        >
          {children}
        </MarkdownTitleLink>
      );
    },
    table: ({ children }: any) => (
      <div className="markdown-table-wrap">
        <table>{children}</table>
      </div>
    ),
    // Theme-safe footnote chrome (remark-gfm emits these). Hide the raw dump;
    // [^1] refs open the sheet instead.
    section: ({ children, className, ...props }: any) => {
      const isFootnotes =
        String(className || "").includes("footnotes") ||
        props["data-footnotes"] != null;
      if (isFootnotes) {
        return (
          <section
            {...props}
            className="markdown-footnotes"
            data-testid="chat-footnotes"
            hidden
            aria-hidden="true"
          >
            {children}
          </section>
        );
      }
      return (
        <section className={className} {...props}>
          {children}
        </section>
      );
    },
    sup: ({ children, ...props }: any) => (
      <sup className="markdown-footnote-ref" {...props}>
        {children}
      </sup>
    ),
  };
}

/** Props for MessageText. `any` = API/handler bags until Wave 4 client generics. */
type MessageTextProps = {
  content?: any;
  markdown?: any;
  className?: string;
  titleRefs?: any;
  headingActionLabel?: string;
  headingActions?: any;
  /** The curator's answer these words are from, ``chat:<message id>``. */
  rec?: string;
  titleLinkMode?: TitleLinkMode;
  onConfirmTitleLink?: (target: ConfirmTitleLinkTarget) => void;
};

export default function MessageText({
  content,
  markdown = false,
  className = "message-text",
  titleRefs = [],
  headingActionLabel = "",
  headingActions = null,
  titleLinkMode = "default",
  onConfirmTitleLink,
  rec = "",
}: MessageTextProps) {
  const text = linkifyKnownTitles(content, titleRefs);
  const footnotes = useMemo(() => parseMarkdownFootnotes(text), [text]);
  const [openId, setOpenId] = useState("");
  const openNote = findFootnote(footnotes, openId);
  const hasMarkdownLinks = text.includes("](/title/");
  const markdownComponents = useMemo(
    () =>
      buildMarkdownComponents({
        onOpenFootnote: setOpenId,
        titleLinkMode,
        onConfirmTitleLink,
        rec,
      }),
    [titleLinkMode, onConfirmTitleLink, rec],
  );
  const components = headingActions && headingActionLabel
    ? {
        ...markdownComponents,
        ...Object.fromEntries(
          ["h1", "h2", "h3", "h4", "h5", "h6"].map((tag) => [
            tag,
            ({ children }: any) => {
              const Heading: any = tag;
              const matches = childText(children).trim() === headingActionLabel;
              return (
                <Heading className={matches ? "agent-media-heading" : undefined}>
                  <span>{children}</span>
                  {matches ? headingActions : null}
                </Heading>
              );
            },
          ]),
        ),
      }
    : markdownComponents;

  useEffect(() => {
    if (!openNote) return undefined;
    const onKey = (event: any) => {
      if (event.key === "Escape") setOpenId("");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openNote]);

  if (markdown || hasMarkdownLinks) {
    return (
      <div className={`${className} markdown-body`}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          rehypePlugins={[[rehypeSanitize, markdownSanitizeSchema]]}
          components={components}
        >
          {text}
        </ReactMarkdown>
        {openNote ? (
          <div
            className="chat-footnote-sheet-scrim"
            onClick={() => setOpenId("")}
          >
            <aside
              className="chat-footnote-sheet"
              role="dialog"
              aria-modal="true"
              aria-label={footnoteSheetLabel(openNote)}
              data-testid="chat-footnote-sheet"
              data-walk-kind={footnoteWalkKind(openNote.id) || undefined}
              onClick={(event) => event.stopPropagation()}
            >
              <p className="chat-footnote-sheet-label">{footnoteSheetLabel(openNote)}</p>
              <p className="chat-footnote-sheet-body">{openNote.text}</p>
              <button
                type="button"
                className="chat-footnote-sheet-close"
                onClick={() => setOpenId("")}
              >
                Close
              </button>
            </aside>
          </div>
        ) : null}
      </div>
    );
  }

  return <p className={className}>{text}</p>;
}
