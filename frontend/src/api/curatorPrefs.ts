import {
  getAuthMe,
  getCurators,
  patchAuthMe,
  type PublicCurator,
} from "./client";
import { resolveActiveCuratorId } from "../lib/curatorSettings";

export interface MyCuratorContext {
  curators: PublicCurator[];
  defaultCuratorId: string;
  defaultYouthCuratorId: string;
  userCuratorId: string | null;
  activeCuratorId: string;
  /** What this member's curator is called, from the server. */
  curatorName?: string;
  isYouth: boolean;
  isOwner: boolean;
}

export async function getMyCuratorContext(): Promise<MyCuratorContext | null> {
  const [mePayload, roster] = await Promise.all([getAuthMe(), getCurators()]);
  const user = (mePayload as { user?: Record<string, unknown> } | null)?.user;
  if (!user) return null;
  const isYouth = Boolean(user.is_youth);
  const isOwner = user.role === "owner";
  const rawCurator = String(user.curator_id || user.default_persona_id || "").trim() || null;
  const curators = Array.isArray(roster?.curators) ? roster.curators : [];
  const defaultCuratorId = String(roster?.default_curator_id || curators[0]?.id || "");
  const defaultYouthCuratorId = String(roster?.default_youth_curator_id || defaultCuratorId);
  const activeCuratorId = resolveActiveCuratorId({
    userCuratorId: rawCurator,
    isYouth,
    defaultCuratorId,
    defaultYouthCuratorId,
    curators,
  });
  return {
    curators,
    defaultCuratorId,
    defaultYouthCuratorId,
    userCuratorId: rawCurator,
    activeCuratorId,
    curatorName: String(user.curator_name || "").trim(),
    isYouth,
    isOwner,
  };
}

export async function patchMyCurator(curatorId: string): Promise<string> {
  const response = (await patchAuthMe({ curator_id: curatorId })) as {
    user?: Record<string, unknown>;
  } | null;
  const user = response?.user;
  const saved = String(user?.curator_id || user?.default_persona_id || curatorId).trim();
  return saved;
}
