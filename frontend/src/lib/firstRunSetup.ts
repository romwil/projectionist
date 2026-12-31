import type {
  FirstRunLibrarySelection,
  FirstRunSetupState,
  FirstRunSetupStep,
  SetupLibraryRole,
} from "../api/types";

export type SetupUiStep = "unlock" | "you" | "plex" | "libraries" | "curator" | "invite" | "done";

export type SetupStepMeta = {
  id: SetupUiStep;
  number: number;
  label: string;
  skippable: boolean;
};

export const FIRST_RUN_STEPS: readonly SetupStepMeta[] = [
  { id: "unlock", number: 1, label: "Unlock", skippable: false },
  { id: "you", number: 2, label: "You", skippable: false },
  { id: "plex", number: 3, label: "Plex server", skippable: false },
  { id: "libraries", number: 4, label: "Libraries", skippable: true },
  { id: "curator", number: 5, label: "Your curator", skippable: true },
  { id: "invite", number: 6, label: "Household", skippable: true },
  { id: "done", number: 7, label: "Done", skippable: false },
];

export const SETUP_VOICES = [
  { id: "warm", label: "Warm", preset: "classic-curator" },
  { id: "dry", label: "Dry", preset: "blunt-archivist" },
  { id: "bookish", label: "Bookish", preset: "academic-critic" },
] as const;

export function uiStepFromServer(step: FirstRunSetupStep, curatorComplete = false): SetupUiStep {
  if (step === "invite") return curatorComplete ? "invite" : "curator";
  return step;
}

export const LIBRARY_ROLE_OPTIONS: readonly { value: SetupLibraryRole; label: string }[] = [
  { value: "movies", label: "Movies" },
  { value: "tv", label: "TV" },
  { value: "kids", label: "Kids" },
  { value: "other", label: "Other" },
];

export type SetupLibraryRow = {
  key: string;
  title: string;
  role: SetupLibraryRole;
  youthSafe: boolean;
  selected: boolean;
  itemCount: number | null;
  path: string;
  rawType?: string;
};

export type RawPlexSection = {
  key?: string | number;
  title?: string;
  type?: string;
  count?: number | null;
  item_count?: number | null;
  path?: string;
  locations?: string[];
};

export function stepIndex(step: SetupUiStep): number {
  const idx = FIRST_RUN_STEPS.findIndex((item) => item.id === step);
  return idx >= 0 ? idx : 0;
}

export function nextStep(step: SetupUiStep): SetupUiStep {
  const idx = stepIndex(step);
  return FIRST_RUN_STEPS[Math.min(idx + 1, FIRST_RUN_STEPS.length - 1)].id;
}

export function prevStep(step: SetupUiStep): SetupUiStep {
  const idx = stepIndex(step);
  const previous = FIRST_RUN_STEPS[Math.max(idx - 1, 0)].id;
  if (previous === "unlock" || previous === "you") return "plex";
  return previous;
}

export type StepRailStatus = "done" | "current" | "skipped" | "pending";

export function stepRailStatus(
  stepId: SetupUiStep,
  activeStep: SetupUiStep,
  state: FirstRunSetupState | null,
): StepRailStatus {
  if (stepId === activeStep) return "current";
  if (stepId === "unlock" || stepId === "you") return "done";
  if (!state) {
    return stepIndex(stepId) < stepIndex(activeStep) ? "done" : "pending";
  }
  if (stepId === "plex") return state.steps.plex.complete ? "done" : "pending";
  if (stepId === "libraries") {
    if (state.steps.libraries.complete) return "done";
    if (state.skipped.includes("libraries")) return "skipped";
    return "pending";
  }
  if (stepId === "curator") {
    if (state.steps.curator.complete) return "done";
    return "pending";
  }
  if (stepId === "invite") {
    if (state.steps.invite.complete) return "done";
    if (state.skipped.includes("invite")) return "skipped";
    return "pending";
  }
  return state.completed ? "done" : "pending";
}

export function inferLibraryRole(title: string, rawType?: string): SetupLibraryRole {
  const lowered = title.trim().toLowerCase();
  if (/\b(kids?|youth|family|children)\b/.test(lowered)) return "kids";
  const kind = String(rawType || "")
    .trim()
    .toLowerCase();
  if (kind === "movie" || kind === "movies") return "movies";
  if (kind === "show" || kind === "shows" || kind === "tv") return "tv";
  if (/\b(tv|shows?|series|episodes?)\b/.test(lowered)) return "tv";
  if (/\b(movies?|films?|cinema)\b/.test(lowered)) return "movies";
  return "other";
}

export function mergePlexSectionsWithSelection(
  sections: RawPlexSection[] | null | undefined,
  savedSelected: FirstRunLibrarySelection[] | null | undefined,
): SetupLibraryRow[] {
  const savedByKey = new Map<string, FirstRunLibrarySelection>();
  const savedByTitle = new Map<string, FirstRunLibrarySelection>();
  const savedList = Array.isArray(savedSelected) ? savedSelected : [];
  for (const item of savedList) {
    if (!item?.title) continue;
    savedByKey.set(String(item.key || item.title).toLowerCase(), item);
    savedByTitle.set(item.title.toLowerCase(), item);
  }
  const hasSaved = savedList.length > 0;

  const rows: SetupLibraryRow[] = [];
  const seen = new Set<string>();
  for (const section of Array.isArray(sections) ? sections : []) {
    const title = String(section?.title || "").trim();
    if (!title) continue;
    const key = String(section?.key ?? title).trim();
    const dedupe = key.toLowerCase();
    if (seen.has(dedupe)) continue;
    seen.add(dedupe);

    const matched = savedByKey.get(dedupe) || savedByTitle.get(title.toLowerCase()) || null;
    const role: SetupLibraryRole = matched?.role || inferLibraryRole(title, section?.type);
    const countCandidate =
      typeof section?.item_count === "number"
        ? section.item_count
        : typeof section?.count === "number"
          ? section.count
          : typeof matched?.item_count === "number"
            ? matched.item_count
            : null;
    const firstLocation = Array.isArray(section?.locations) ? section.locations[0] : "";
    const path = String(section?.path || firstLocation || matched?.path || "").trim();
    const selected = hasSaved
      ? Boolean(matched)
      : role === "movies" || role === "tv" || role === "kids";
    rows.push({
      key,
      title,
      role,
      youthSafe: Boolean(matched?.youth_safe) || role === "kids",
      selected,
      itemCount: countCandidate,
      path,
      rawType: section?.type,
    });
  }

  for (const saved of savedList) {
    const title = String(saved?.title || "").trim();
    if (!title) continue;
    const key = String(saved?.key || title).trim();
    const dedupe = key.toLowerCase();
    if (seen.has(dedupe) || rows.some((row) => row.title.toLowerCase() === title.toLowerCase())) {
      continue;
    }
    seen.add(dedupe);
    const role: SetupLibraryRole = saved.role || inferLibraryRole(title);
    rows.push({
      key,
      title,
      role,
      youthSafe: Boolean(saved.youth_safe) || role === "kids",
      selected: true,
      itemCount: typeof saved.item_count === "number" ? saved.item_count : null,
      path: String(saved.path || "").trim(),
    });
  }

  return rows;
}

export function buildLibrarySavePayload(rows: SetupLibraryRow[]): {
  selected_libraries: FirstRunLibrarySelection[];
  movie_section?: string;
  tv_section?: string;
  kids_section?: string;
} {
  const chosen = rows.filter((row) => row.selected && row.title.trim());
  const selected_libraries: FirstRunLibrarySelection[] = chosen.map((row) => ({
    key: row.key || row.title.trim(),
    title: row.title.trim(),
    role: row.role,
    youth_safe: row.role === "kids" || row.youthSafe,
    ...(typeof row.itemCount === "number" ? { item_count: row.itemCount } : {}),
    ...(row.path ? { path: row.path } : {}),
  }));

  const movie = chosen.find((row) => row.role === "movies");
  const tv = chosen.find((row) => row.role === "tv");
  const kids = chosen.find((row) => row.role === "kids" || row.youthSafe);

  return {
    selected_libraries,
    ...(movie ? { movie_section: movie.title.trim() } : {}),
    ...(tv ? { tv_section: tv.title.trim() } : {}),
    ...(kids ? { kids_section: kids.title.trim() } : {}),
  };
}

export function formatLibraryMeta(
  row: Pick<SetupLibraryRow, "role" | "itemCount" | "path">,
): string {
  const parts: string[] = [];
  if (typeof row.itemCount === "number" && row.itemCount >= 0) {
    const formatted = row.itemCount.toLocaleString("en-US");
    const unit =
      row.role === "tv"
        ? row.itemCount === 1
          ? "show"
          : "shows"
        : row.role === "other"
          ? row.itemCount === 1
            ? "item"
            : "items"
          : row.itemCount === 1
            ? "title"
            : "titles";
    parts.push(`${formatted} ${unit}`);
  }
  if (row.path) parts.push(row.path);
  return parts.join(" · ");
}

export function setupReminderSummary(skipped: readonly FirstRunSetupStep[] = []): string {
  const labels: string[] = [];
  if (skipped.includes("libraries")) labels.push("choose libraries");
  if (skipped.includes("invite")) labels.push("invite your household");
  if (labels.length === 0) return "Finish setting up on Admin Home whenever you're ready.";
  if (labels.length === 1) return `Finish setting up: ${labels[0]} whenever you're ready.`;
  return `Finish setting up: ${labels.join(" or ")} whenever you're ready.`;
}

export function curatorFirstLine(name: string, greeting?: string): string {
  const who = name.trim() || "your curator";
  const template = String(greeting || "").trim();
  if (template) return template.replaceAll("{curator_name}", who);
  return `Hi — I'm ${who}. What should we dig into today?`;
}
