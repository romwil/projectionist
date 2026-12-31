import type { CuratorsRosterResponse, PublicCurator } from "../api/client";

export type CuratorTone = "accent" | "success" | "warning" | "rose" | "slate";

const KNOWN_TONES = new Set<string>(["accent", "success", "warning", "rose", "slate"]);

export function curatorToneModifier(accentTone: string | null | undefined): CuratorTone {
  const cleaned = String(accentTone || "")
    .trim()
    .toLowerCase();
  if (KNOWN_TONES.has(cleaned)) return cleaned as CuratorTone;
  return "accent";
}

export function resolveActiveCuratorId({
  userCuratorId,
  isYouth = false,
  defaultCuratorId,
  defaultYouthCuratorId,
  curators,
}: {
  userCuratorId?: string | null;
  isYouth?: boolean;
  defaultCuratorId?: string | null;
  defaultYouthCuratorId?: string | null;
  curators: PublicCurator[];
}): string {
  const knownIds = new Set(curators.map((c) => c.id));
  const chosen = String(userCuratorId || "").trim();
  if (chosen && knownIds.has(chosen)) return chosen;

  if (isYouth) {
    const youthDefault = String(defaultYouthCuratorId || "").trim();
    if (youthDefault && knownIds.has(youthDefault)) return youthDefault;
    const firstYouth = curators.find((c) => c.youth_friendly);
    if (firstYouth) return firstYouth.id;
  }

  const adultDefault = String(defaultCuratorId || "").trim();
  if (adultDefault && knownIds.has(adultDefault)) return adultDefault;

  return curators[0]?.id || chosen || "";
}

export interface ProfileCuratorSummary {
  name: string;
  subtitle: string;
  note: string;
  initial: string;
  tone: CuratorTone;
}

export function resolveProfileCuratorView({
  user,
  roster,
  householdPersona,
}: {
  user: {
    curator_id?: string | null;
    default_persona_id?: string | null;
    is_youth?: boolean;
  } | null;
  roster: CuratorsRosterResponse | null;
  householdPersona: { curator_name?: string; persona_identity?: string } | null;
}): ProfileCuratorSummary {
  const explicitId = String(user?.curator_id || user?.default_persona_id || "").trim();
  const curators = roster?.curators || [];

  if (explicitId) {
    const matched = curators.find((c) => c.id === explicitId);
    if (matched) {
      return {
        name: matched.name,
        subtitle: matched.tagline || matched.personality,
        note: matched.sample_note || "Writes your notes and your Sunday letter.",
        initial: matched.avatar || matched.name.charAt(0).toUpperCase() || "C",
        tone: curatorToneModifier(matched.accent_tone),
      };
    }
  }

  if (householdPersona?.curator_name) {
    return {
      name: householdPersona.curator_name,
      subtitle: (householdPersona.persona_identity || "").replaceAll(
        "{curator_name}",
        householdPersona.curator_name,
      ),
      note: "Writes your notes and your Sunday letter.",
      initial: householdPersona.curator_name.charAt(0).toUpperCase() || "C",
      tone: "accent",
    };
  }

  if (curators.length) {
    const fallbackId = resolveActiveCuratorId({
      userCuratorId: explicitId,
      isYouth: Boolean(user?.is_youth),
      defaultCuratorId: roster?.default_curator_id,
      defaultYouthCuratorId: roster?.default_youth_curator_id,
      curators,
    });
    const fallback = curators.find((c) => c.id === fallbackId) || curators[0];
    return {
      name: fallback.name,
      subtitle: fallback.tagline || fallback.personality,
      note: fallback.sample_note || "Writes your notes and your Sunday letter.",
      initial: fallback.avatar || fallback.name.charAt(0).toUpperCase() || "C",
      tone: curatorToneModifier(fallback.accent_tone),
    };
  }

  return {
    name: "Your curator",
    subtitle: "",
    note: "Writes your notes and your Sunday letter.",
    initial: "C",
    tone: "accent",
  };
}
