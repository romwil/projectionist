import type { JsParam } from "../api/types";
/**
 * Unsaved edits on Admin → Connections.
 *
 * `drafts` maps each edited field to the value it had before the first edit
 * (masked secrets start as ""). PUT /api/settings replaces the whole settings
 * object and keeps a stored secret when its field is blank, so saving one card
 * sends the full settings with every *other* card's drafts put back to where
 * they started: one card's Save never stores another card's half-typed edit.
 */
export type ConnectionDrafts = Record<string, unknown>;

/** Record a field as edited, keeping the value it had before the first edit. */
export function markDraft(
  drafts: ConnectionDrafts,
  field: string,
  original: unknown,
): ConnectionDrafts {
  if (Object.prototype.hasOwnProperty.call(drafts, field)) return drafts;
  return { ...drafts, [field]: original ?? "" };
}

/** Forget the drafts for these fields (they were saved). */
export function clearDrafts(drafts: ConnectionDrafts, fields: readonly string[]): ConnectionDrafts {
  if (!fields.some((field) => Object.prototype.hasOwnProperty.call(drafts, field))) return drafts;
  const next: ConnectionDrafts = { ...drafts };
  for (const field of fields) delete next[field];
  return next;
}

/** Whether any of these fields (or any field at all) has an unsaved edit. */
export function hasDrafts(drafts: ConnectionDrafts, fields?: readonly string[]): boolean {
  if (!fields) return Object.keys(drafts).length > 0;
  return fields.some((field) => Object.prototype.hasOwnProperty.call(drafts, field));
}

/** Full settings payload that saves `fields` and leaves other cards' drafts unsaved. */
export function cardSavePayload(
  settings: JsParam,
  drafts: ConnectionDrafts,
  fields: readonly string[],
): JsParam {
  const payload: JsParam = { ...(settings || {}) };
  for (const [field, original] of Object.entries(drafts)) {
    if (!fields.includes(field)) payload[field] = original;
  }
  return payload;
}

/** Current values of drafts outside `fields`, to keep them on screen after a save. */
export function otherDraftValues(
  settings: JsParam,
  drafts: ConnectionDrafts,
  fields: readonly string[],
): JsParam {
  const out: JsParam = {};
  for (const field of Object.keys(drafts)) {
    if (!fields.includes(field)) out[field] = settings?.[field];
  }
  return out;
}

/** Test failed: say plainly that the typed values were not kept. */
export function testFailureMessage(message: unknown, unsaved: boolean): string {
  const reason = String(message ?? "").trim() || "The test failed.";
  if (!unsaved) return reason;
  const sentence = /[.!?]$/.test(reason) ? reason : `${reason}.`;
  return `Not saved: ${sentence} Fix it and test again, or choose Save to keep it anyway.`;
}
