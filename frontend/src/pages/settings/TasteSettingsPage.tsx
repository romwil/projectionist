import { useEffect, useMemo, useState } from "react";
import { deleteTasteCluster, getTasteProfile, patchTasteProfile, submitTasteQuiz } from "../../api/client";
import SettingsPageHeader from "../../components/settings/SettingsPageHeader";
import SettingsPanel from "../../components/settings/SettingsPanel";
import { ActionError, PartError, Skeleton } from "../../components/states";
import { clampTasteWeight, formatTasteWeight } from "../../lib/tasteWeight.js";

const QUIZ_OPTIONS = [
  "animation",
  "comedy",
  "adventure",
  "family",
  "fantasy",
  "sci-fi",
  "mystery",
  "musical",
];

export default function TasteSettingsPage({ embedded = false }: { embedded?: boolean }) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [clusters, setClusters] = useState<any[]>([]);
  const [drafts, setDrafts] = useState<any>({});
  const [status, setStatus] = useState<any | null>(null);
  const [error, setError] = useState("");
  const [quizLikes, setQuizLikes] = useState<any[]>([]);
  const [quizBusy, setQuizBusy] = useState(false);

  function reload() {
    setLoading(true);
    getTasteProfile()
      .then((data) => {
        const list = Array.isArray(data?.clusters) ? data.clusters : [];
        setClusters(list);
        const next = {};
        for (const cluster of list) {
          (next as any)[cluster.cluster_tag] = {
            weight: clampTasteWeight(cluster.weight),
            explicit_lock: Boolean(cluster.explicit_lock),
          };
        }
        setDrafts(next);
        setError("");
      })
      .catch((err) => {
        setError((err as { message?: string }).message || "Could not load taste profile.");
      })
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    reload();
  }, []);

  const dirty = useMemo(() => {
    return clusters.some((cluster) => {
      const draft = drafts[cluster.cluster_tag];
      if (!draft) return false;
      return (
        Number(draft.weight).toFixed(3) !== Number(cluster.weight).toFixed(3) ||
        Boolean(draft.explicit_lock) !== Boolean(cluster.explicit_lock)
      );
    });
  }, [clusters, drafts]);

  async function handleSave(event: any) {
    event.preventDefault();
    const payload = clusters
      .map((cluster) => {
        const draft = drafts[cluster.cluster_tag];
        if (!draft) return null;
        if (
          Number(draft.weight).toFixed(3) === Number(cluster.weight).toFixed(3) &&
          Boolean(draft.explicit_lock) === Boolean(cluster.explicit_lock)
        ) {
          return null;
        }
        return {
          cluster_tag: cluster.cluster_tag,
          weight: clampTasteWeight(draft.weight),
          explicit_lock: Boolean(draft.explicit_lock),
        };
      })
      .filter(Boolean);
    if (!payload.length) {
      setStatus({ type: "success", message: "Nothing to save." });
      return;
    }
    setSaving(true);
    setStatus(null);
    try {
      await patchTasteProfile(payload);
      setStatus({
        type: "success",
        message: "Taste weights saved. Locked clusters stay put on refresh.",
      });
      reload();
    } catch (err: any) {
      setStatus({ type: "error", message: (err as { message?: string }).message || "Could not save taste profile." });
    } finally {
      setSaving(false);
    }
  }

  async function handleReset(tag: any) {
    setSaving(true);
    try {
      await deleteTasteCluster(tag);
      setStatus({ type: "success", message: `Removed your override for “${tag}”.` });
      reload();
    } catch (err: any) {
      setStatus({ type: "error", message: (err as { message?: string }).message || "Could not reset cluster." });
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <div className="settings-stack" data-testid="settings-taste">
        {embedded ? null : <SettingsPageHeader title="Taste">Taste</SettingsPageHeader>}
        <Skeleton kind="line" count={4} testId="taste-loading" label="Loading taste" />
      </div>
    );
  }

  return (
    <div className="settings-stack" data-testid="settings-taste">
      {embedded ? null : (
        <SettingsPageHeader title="Taste">
          Tune what Projectionist leans toward. Lock is opt-in — weekly refresh
          will drift unlocked clusters.
        </SettingsPageHeader>
      )}

      {error ? <PartError cause={error} onRetry={() => reload()} testId="taste-load-failed" /> : null}
      {status?.type === "error" ? <ActionError message={status.message} testId="taste-status" /> : null}

      <form onSubmit={handleSave}>
        <SettingsPanel title="Quick taste quiz">
          <p className="settings-field-hint">
            Tap a few moods you like — we seed your taste weights so rails and chat start closer to you.
          </p>
          <div className="taste-quiz-chips" data-testid="taste-quiz-chips">
            {QUIZ_OPTIONS.map((tag) => {
              const on = quizLikes.includes(tag);
              return (
                <button
                  key={tag}
                  type="button"
                  className={`taste-quiz-chip${on ? " is-on" : ""}`}
                  data-testid={`taste-quiz-${tag}`}
                  onClick={() =>
                    setQuizLikes((prev) =>
                      on ? prev.filter((t) => t !== tag) : [...prev, tag],
                    )
                  }
                >
                  {tag}
                </button>
              );
            })}
          </div>
          <button
            type="button"
            className="primary"
            disabled={quizBusy || !quizLikes.length}
            data-testid="taste-quiz-submit"
            onClick={async () => {
              setQuizBusy(true);
              setStatus(null);
              try {
                await submitTasteQuiz({ likes: quizLikes });
                setStatus({ type: "success", message: "Taste quiz saved." });
                setQuizLikes([]);
                reload();
              } catch (err: any) {
                setStatus({ type: "error", message: (err as { message?: string }).message || "Quiz failed." });
              } finally {
                setQuizBusy(false);
              }
            }}
          >
            {quizBusy ? "Saving…" : "Apply quiz picks"}
          </button>
        </SettingsPanel>

        <SettingsPanel title="Your clusters" testId="taste-clusters-panel">
          {!clusters.length ? (
            <p className="status status-secondary">
              No taste clusters yet. Rate a few titles or chat with the curator — then come back to
              tune the weights.
            </p>
          ) : (
            <ul className="taste-cluster-list" data-testid="taste-cluster-list">
              {clusters.map((cluster) => {
                const draft = drafts[cluster.cluster_tag] || {
                  weight: clampTasteWeight(cluster.weight),
                  explicit_lock: Boolean(cluster.explicit_lock),
                };
                return (
                  <li
                    key={cluster.cluster_tag}
                    className="taste-cluster-row"
                    data-testid={`taste-row-${cluster.cluster_tag}`}
                  >
                    <div className="taste-cluster-meta">
                      <strong>{cluster.cluster_tag}</strong>
                      <span className="status status-secondary">
                        {formatTasteWeight(draft.weight)}
                        {cluster.source === "user" ? " · your override" : " · from library taste"}
                      </span>
                    </div>
                    <label className="taste-weight-slider">
                      <span className="visually-hidden">Weight for {cluster.cluster_tag}</span>
                      <input
                        type="range"
                        min="0"
                        max="1"
                        step="0.05"
                        value={clampTasteWeight(draft.weight)}
                        onChange={(event) =>
                          setDrafts((prev: any) => ({
                            ...prev,
                            [cluster.cluster_tag]: {
                              ...draft,
                              weight: clampTasteWeight(event.target.value),
                            },
                          }))
                        }
                        data-testid={`taste-weight-${cluster.cluster_tag}`}
                      />
                    </label>
                    <label className="taste-lock">
                      <input
                        type="checkbox"
                        checked={Boolean(draft.explicit_lock)}
                        onChange={(event) =>
                          setDrafts((prev: any) => ({
                            ...prev,
                            [cluster.cluster_tag]: {
                              ...draft,
                              explicit_lock: event.target.checked,
                            },
                          }))
                        }
                        data-testid={`taste-lock-${cluster.cluster_tag}`}
                      />
                      Lock so the weekly refresh leaves this one alone
                    </label>
                    {cluster.source === "user" ? (
                      <button
                        type="button"
                        className="text-button"
                        onClick={() => handleReset(cluster.cluster_tag)}
                        disabled={saving}
                        data-testid={`taste-reset-${cluster.cluster_tag}`}
                      >
                        Reset
                      </button>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
        </SettingsPanel>

        {status && status.type !== "error" ? (
          <p className="status status-success" data-testid="taste-status">
            {status.message}
          </p>
        ) : null}

        <div className="settings-actions">
          <button
            type="submit"
            className="primary"
            disabled={saving || !dirty}
            data-testid="taste-save"
          >
            {saving ? "Saving…" : "Save taste"}
          </button>
        </div>
      </form>
    </div>
  );
}
