import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getFeatures } from "../../api/client";

type PlexCollectionsChatRowProps = {
  enabled?: boolean;
};

/** Chat already proposes Plex collections; this row opens that path. */
export default function PlexCollectionsChatRow({ enabled }: PlexCollectionsChatRowProps) {
  const [fromFeatures, setFromFeatures] = useState(false);

  useEffect(() => {
    if (enabled) return;
    let alive = true;
    getFeatures()
      .then((body: { features?: { plex_collections_enabled?: boolean } }) => {
        if (alive) setFromFeatures(Boolean(body?.features?.plex_collections_enabled));
      })
      .catch(() => {
        if (alive) setFromFeatures(false);
      });
    return () => {
      alive = false;
    };
  }, [enabled]);

  if (!enabled && !fromFeatures) return null;
  return (
    <section className="owner-tool-card" data-testid="plex-collections-chat">
      <h2>Plex collections</h2>
      <p className="owner-tool-lead">
        The curator proposes a collection in Chat. You confirm before anything is written to Plex.
      </p>
      <Link className="ghost" to="/chat" data-testid="plex-collections-open-chat">
        Open Chat
      </Link>
    </section>
  );
}
