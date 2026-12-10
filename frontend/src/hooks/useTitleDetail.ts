import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { ApiError, LibraryItem } from "../api/types";
import { readCachedTitleDetail, titleDetailCacheKey, writeCachedTitleDetail } from "../lib/titleDetailCache";

export function buildTitleDetailFetchQuery(idType?: string) {
  const params = new URLSearchParams();
  if (idType && idType !== "tmdb") params.set("id_type", idType);
  params.set("enrich", "0");
  return params;
}

type DetailUpdate = LibraryItem | null | ((prev: LibraryItem | null) => LibraryItem | null);

/**
 * Load title detail with fast local paint (enrich=0) then progressive TMDB enrichment.
 * A title already loaded this session paints from memory at once and refreshes
 * with a single enriched request.
 */
export function useTitleDetail({ mediaType, itemId, idType = "tmdb", enabled = true }: { mediaType?: string; itemId?: string | number; idType?: string; enabled?: boolean }) {
  const key = enabled ? titleDetailCacheKey(mediaType, itemId, idType) : "";
  const [detail, setDetailState] = useState<LibraryItem | null>(() => readCachedTitleDetail(key));
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(Boolean(enabled && mediaType && itemId && !readCachedTitleDetail(key)));
  const keyRef = useRef(key);
  keyRef.current = key;

  const setDetail = useCallback((next: DetailUpdate) => {
    setDetailState((prev) => {
      const value = typeof next === "function" ? next(prev) : next;
      if (value) writeCachedTitleDetail(keyRef.current, value);
      return value;
    });
  }, []);

  useEffect(() => {
    if (!enabled || !mediaType || !itemId) {
      setDetailState(null);
      setError("");
      setLoading(false);
      return undefined;
    }

    const cacheKey = titleDetailCacheKey(mediaType, itemId, idType);
    const cached = readCachedTitleDetail(cacheKey);
    setDetailState(cached);
    setError("");
    setLoading(!cached);

    const controller = new AbortController();
    const enrichController = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 12_000);

    const params = buildTitleDetailFetchQuery(idType);
    const enrichParams = new URLSearchParams(params);
    enrichParams.set("enrich", "1");
    const fetchEnriched = () =>
      api<LibraryItem>(`/title/${mediaType}/${itemId}?${enrichParams.toString()}`, {
        signal: enrichController.signal,
      })
        .then((enriched) => {
          if (!enriched) return;
          writeCachedTitleDetail(cacheKey, enriched);
          setDetailState(enriched);
        })
        .catch((err: unknown) => {
          // A remembered title that is now gone: drop it rather than keep a stale page.
          if (cached && (err as ApiError)?.status === 404) {
            writeCachedTitleDetail(cacheKey, null);
            setDetailState(null);
            setError((err as ApiError).message || "Title not available");
          }
        });

    if (cached) {
      window.clearTimeout(timeoutId);
      fetchEnriched();
    } else {
      const query = params.toString() ? `?${params.toString()}` : "";
      api<LibraryItem>(`/title/${mediaType}/${itemId}${query}`, { signal: controller.signal })
        .then((data) => {
          writeCachedTitleDetail(cacheKey, data);
          setDetailState(data);
          setLoading(false);
          fetchEnriched();
        })
        .catch((err: unknown) => {
          setLoading(false);
          const error = err as ApiError;
          if (error?.name === "AbortError") {
            setError("Timed out loading this title. Try again.");
            return;
          }
          setError(error.message || "Failed to load title");
        })
        .finally(() => window.clearTimeout(timeoutId));
    }

    return () => {
      window.clearTimeout(timeoutId);
      controller.abort();
      enrichController.abort();
    };
  }, [mediaType, itemId, idType, enabled]);

  return { detail, setDetail, error, loading };
}
