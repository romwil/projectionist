type WithFacts = { facts_pending?: boolean } | null | undefined;

const WAITS_MS = [3_000, 5_000, 10_000, 15_000];

/**
 * A page opens with what the library knows. When the server says more is on its way
 * (`facts_pending`), ask again a few times and show the complete answer. Returns a stop.
 */
export function followLateFacts<T extends WithFacts>(
  first: T,
  load: () => Promise<T>,
  show: (complete: T) => void,
): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let stopped = false;

  const next = (attempt: number) => {
    if (stopped || attempt >= WAITS_MS.length) return;
    timer = setTimeout(async () => {
      let found: T | undefined;
      try {
        found = await load();
      } catch {
        // The page is already open; try again later.
      }
      if (stopped) return;
      if (found && !found.facts_pending) show(found);
      else next(attempt + 1);
    }, WAITS_MS[attempt]);
  };

  if (first?.facts_pending) next(0);
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}

/** An episode's late facts, without undoing what was marked watched while they were on their way. */
export function withLateEpisodeFacts(shown: any, late: any): any {
  if (!shown) return late;
  const progress = new Map((shown.season_episodes || []).map((one: any) => [String(one.rating_key), one.progress]));
  return {
    ...late,
    watched: shown.watched,
    progress: shown.progress,
    resume: shown.resume,
    season_episodes: (late.season_episodes || []).map((one: any) => ({
      ...one,
      progress: progress.get(String(one.rating_key)) ?? one.progress,
    })),
  };
}
