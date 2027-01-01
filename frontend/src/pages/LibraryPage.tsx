import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { useConfirmModal } from "../hooks/useConfirmModal";
import { deleteLibraryPage, getLibraryPage, listLibraryPages } from "../api/client";
import AppShell from "../layouts/AppShell";
import BackLink from "../components/BackLink";
import { Skeleton } from "../components/states";
import AnswerSources from "../components/AnswerSources";
import MessageText from "../components/MessageText";
import TitleCard from "../components/TitleCard";
import AgentAvatar from "../components/AgentAvatar";
import ShareActionMenu from "../components/ShareActionMenu";
import { savedLibraryChatHref } from "../lib/backNav.js";
import { libraryHubPath, librarySavedPath } from "../lib/libraryTabs.js";
import { librarySharePrivacyNote } from "../lib/householdSocial.js";
import { savedLibraryBlocks } from "../lib/savedLibraryBlocks";
import { GENERIC_CURATOR_NAME } from "../lib/curatorName";

function groupedByDate(pages: any) {
  return pages.reduce((groups: any, page: any) => {
    const date = new Date(page.created_at * 1000).toLocaleDateString();
    (groups[date] ||= []).push(page);
    return groups;
  }, {});
}

type LibraryPageProps = {
  /** Inside the Library hub's Saved tab: the list only, no shell or heading. */
  embedded?: boolean;
};

export default function LibraryPage({ embedded = false }: LibraryPageProps) {
  const { pageId } = useParams();
  const navigate = useNavigate();
  const { confirm, modal } = useConfirmModal();
  const [pages, setPages] = useState<any[]>([]);
  const [page, setPage] = useState<any | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (pageId) getLibraryPage(pageId).then(setPage);
    else listLibraryPages(query).then(setPages);
  }, [pageId, query]);
  useEffect(() => {
    if (pageId && new URLSearchParams(window.location.search).get("print") === "1" && page) window.print();
  }, [pageId, page]);

  async function archive(entry: any) {
    if (
      !(await confirm({
        title: "Archive saved response",
        body: `Archive "${entry.name}"?`,
        confirmLabel: "Archive",
        danger: true,
      }))
    ) {
      return;
    }
    await deleteLibraryPage(entry.id);
    setPages((current) => current.filter((item) => item.id !== entry.id));
  }

  if (pageId) {
    const blocks = page?.content?.blocks || [];
    return (
      <AppShell className="app-root explore-page" title={page?.name || "Saved response"} actions={<BackLink fallbackTo={librarySavedPath()} />}>
        <main className="explore-main">
          <section className="explore-section library-detail-section" data-testid="library-detail-page">
            <div className="section-heading library-detail-heading">
              <p className="eyebrow">Saved curator library</p>
              <h1>{page?.name || "Saved response"}</h1>
              {!page ? <Skeleton kind="line" count={3} testId="library-saved-loading" label="Loading saved response" /> : null}
              {page ? (
                <div className="library-detail-meta" data-testid="library-detail-meta">
                  <span className="library-privacy-pill" data-testid="library-privacy-pill">
                    Household only
                  </span>
                  {page.persona?.name ? (
                    <span className="message-agent-meta library-persona-badge">
                      <AgentAvatar name={page.persona.name} />
                      <span>{page.persona.name}</span>
                    </span>
                  ) : null}
                  <p className="library-privacy-note">{librarySharePrivacyNote()}</p>
                  {page.summary ? (
                    <p className="library-detail-summary" data-testid="library-detail-summary">
                      {page.summary}
                    </p>
                  ) : null}
                </div>
              ) : null}
            </div>
            {savedLibraryBlocks(blocks).map((block, index) => {
              if (block.kind === "title_cards" || block.kind === "recommendations") {
                return <div className="inline-cards" key={index}>{(block as any).items.map((item: any) => <TitleCard key={`${item.media_type}-${item.tmdb_id || item.tvdb_id || item.title}`} item={item} compact />)}</div>;
              }
              if (block.kind === "suggested_replies") {
                return (
                  <div className="suggested-replies" key={index} aria-label="Continue this saved conversation">
                    {block.replies.map((reply: any) => (
                      <button
                        type="button"
                        className="suggested-reply-chip"
                        key={reply}
                        onClick={() => navigate(savedLibraryChatHref(page.id, reply))}
                      >
                        {reply}
                      </button>
                    ))}
                  </div>
                );
              }
              if (block.kind === "sources") {
                return <AnswerSources key={index} blocks={[block]} />;
              }
              if (block.kind === "persona_consult") {
                const name = block.persona || GENERIC_CURATOR_NAME;
                const lead = block.lead || `I asked ${name} and they said`;
                return (
                  <aside className="persona-consult-quote" key={index} aria-label={`Consulted ${name}`}>
                    <p className="persona-consult-lead">{lead}…</p>
                    <div className="persona-consult-answer">
                      <MessageText content={block.answer} markdown />
                    </div>
                  </aside>
                );
              }
              return <MessageText key={index} content={block.content} markdown />;
            })}
            {page ? <div className="library-detail-actions">
              <ShareActionMenu
                page={page}
                content={page.content}
                name={page.name}
                sourceSessionId={page.source_session_id}
                sourceMessageId={page.source_message_id}
                extraActions={[{ label: "Chat from here", icon: "forum", onClick: () => navigate(savedLibraryChatHref(page.id)) }]}
              />
            </div> : null}
          </section>
        </main>
        {modal}
      </AppShell>
    );
  }
  const listBody = (
    <section className="explore-section">
        {embedded ? null : <div className="section-heading"><p className="eyebrow">Your saved curator responses</p><h1>Library</h1></div>}
        <label className="library-search">
          <span className="material-symbols-outlined" aria-hidden="true">search</span>
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search saved responses" aria-label="Search saved responses" />
        </label>
        {Object.entries(groupedByDate(pages)).map(([date, entries]) => <div key={date}><h2>{date}</h2>{(entries as any).map((entry: any) => (
          <article className="thread-row library-row" key={entry.id}>
            <button type="button" className="library-row-main" onClick={() => navigate(`${librarySavedPath()}/${encodeURIComponent(entry.id)}`)}>
              <span className="library-row-title"><strong>{entry.name}</strong>{entry.persona?.name ? <span className="message-agent-meta library-persona-badge"><AgentAvatar name={entry.persona.name} /><span>{entry.persona.name}</span></span> : null}</span>
              <em>{entry.summary || entry.searchable_text.slice(0, 160)}</em>
            </button>
            <ShareActionMenu
              page={entry}
              content={entry.content}
              name={entry.name}
              sourceSessionId={entry.source_session_id}
              sourceMessageId={entry.source_message_id}
              extraActions={[
                { label: "Open", icon: "open_in_new", onClick: () => navigate(`${librarySavedPath()}/${encodeURIComponent(entry.id)}`) },
                { label: "Chat from here", icon: "forum", onClick: () => navigate(savedLibraryChatHref(entry.id)) },
                { label: "Archive", icon: "archive", onClick: () => archive(entry) },
              ]}
            />
          </article>
        ))}</div>)}
      </section>
  );
  if (embedded) {
    return <div data-testid="library-hub-panel-saved">{listBody}{modal}</div>;
  }
  return (
    <AppShell className="app-root explore-page" title="Library" actions={<BackLink fallbackTo={libraryHubPath()} />}>
      <main className="explore-main">{listBody}</main>
      {modal}
    </AppShell>
  );
}
