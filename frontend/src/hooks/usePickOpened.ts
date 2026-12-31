import { useEffect } from "react";
import { markPickOpened } from "../api/client";

/** Tell the server once that a title from one of the curator's answers was opened. */
export function usePickOpened(rec: string, ratingKey: unknown) {
  const key = String(ratingKey || "").trim();
  useEffect(() => {
    if (rec.startsWith("chat:") && key) markPickOpened(rec, key).catch(() => {});
  }, [rec, key]);
}
