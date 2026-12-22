import { Suspense, createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { titleDetailTargetFromItem } from "../lib/titleDetailDrawer.js";
import { titleDetailPreviewFromItem, type TitleDetailPreview } from "../lib/titleDetailCache";
import { lazyPage } from "../lib/lazyPage";

// Lazy so the drawer and its dialogs stay out of the entry chunk until the first poster click.
const loadTitleDetailDrawer = () => import("./TitleDetailDrawer");
const TitleDetailDrawer = lazyPage(loadTitleDetailDrawer);

/** Fetch the drawer chunk once the page is idle, so the first poster click does not wait on it. */
function prefetchTitleDetailDrawer() {
  if (typeof window === "undefined") return () => {};
  const run = () => {
    loadTitleDetailDrawer().catch(() => {});
  };
  const idle = (window as any).requestIdleCallback as undefined | ((cb: () => void, opts?: { timeout: number }) => number);
  if (idle) {
    const handle = idle(run, { timeout: 4000 });
    return () => (window as any).cancelIdleCallback?.(handle);
  }
  const handle = window.setTimeout(run, 2000);
  return () => window.clearTimeout(handle);
}

type TitleDetailTarget = {
  mediaType: "movie" | "show";
  itemId: string;
  idType?: string;
  /** Card fields (title, poster, year) so the drawer paints before the API answers. */
  preview?: TitleDetailPreview | null;
};

type OpenTitleDetailOptions = {
  triggerEl?: HTMLElement | null;
  onDeleted?: (info?: unknown) => void;
  deleteDefaultMode?: string;
  deleteSurface?: string;
};

type TitleDetailOverlayApi = {
  openTitleDetail: (itemOrTarget: unknown, options?: OpenTitleDetailOptions) => boolean;
  closeTitleDetail: () => void;
  isOpen: boolean;
};

const TitleDetailOverlayContext = createContext<TitleDetailOverlayApi | null>(null);

type TitleDetailOverlayProviderProps = {
  children?: React.ReactNode;
};

/**
 * App-wide title detail overlay. Poster/card clicks open the drawer modal in
 * place so chat/explore/search scroll position stays underneath.
 */
export function TitleDetailOverlayProvider({ children }: TitleDetailOverlayProviderProps) {
  const location = useLocation();
  const [target, setTarget] = useState<TitleDetailTarget | null>(null);
  const [drawerOptions, setDrawerOptions] = useState<OpenTitleDetailOptions>({});
  const returnFocusRef = useRef<any>(null);
  const [drawerMounted, setDrawerMounted] = useState(false);
  if (target && !drawerMounted) setDrawerMounted(true);

  const closeTitleDetail = useCallback(() => {
    setTarget(null);
    setDrawerOptions({});
  }, []);

  // The overlay opens in place (no navigation). Any navigation after that —
  // a genre, person or decade link inside it, Back, a Watch route — leaves the
  // overlay's page, so close it. Left open, it covered the new page and kept the
  // body scroll-locked until a full refresh.
  useEffect(() => prefetchTitleDetailDrawer(), []);

  const openedAtKey = useRef<string | null>(null);
  useEffect(() => {
    if (!target) {
      openedAtKey.current = null;
      return;
    }
    if (openedAtKey.current === null) {
      openedAtKey.current = location.key;
      return;
    }
    if (openedAtKey.current !== location.key) closeTitleDetail();
  }, [location.key, target, closeTitleDetail]);

  const openTitleDetail = useCallback((itemOrTarget: unknown, options: OpenTitleDetailOptions = {}) => {
    const targetFromItem = titleDetailTargetFromItem(itemOrTarget);
    const raw = itemOrTarget as { mediaType?: string; itemId?: string | number; idType?: string } | null;
    const nextTarget: any =
      targetFromItem ||
      (raw?.mediaType && raw?.itemId
        ? {
            mediaType: raw.mediaType === "show" ? "show" : "movie",
            itemId: String(raw.itemId),
            idType: raw.idType || "tmdb",
          }
        : null);
    if (!nextTarget) return false;
    nextTarget.preview = titleDetailPreviewFromItem(itemOrTarget as any);
    if (options.triggerEl) {
      returnFocusRef.current = options.triggerEl;
    }
    setDrawerOptions({
      onDeleted: options.onDeleted,
      deleteDefaultMode: options.deleteDefaultMode,
      deleteSurface: options.deleteSurface,
    });
    setTarget(nextTarget);
    return true;
  }, []);

  const value = useMemo(
    () => ({
      openTitleDetail,
      closeTitleDetail,
      isOpen: Boolean(target),
    }),
    [closeTitleDetail, openTitleDetail, target],
  );

  return (
    <TitleDetailOverlayContext.Provider value={value}>
      {children}
      {drawerMounted ? (
        <Suspense fallback={null}>
          <TitleDetailDrawer
            open={Boolean(target)}
            target={target}
            returnFocusRef={returnFocusRef}
            onClose={closeTitleDetail}
            onDeleted={drawerOptions.onDeleted}
            deleteDefaultMode={drawerOptions.deleteDefaultMode}
            deleteSurface={drawerOptions.deleteSurface || ""}
          />
        </Suspense>
      ) : null}
    </TitleDetailOverlayContext.Provider>
  );
}

export function useTitleDetailOverlay() {
  const context = useContext(TitleDetailOverlayContext);
  if (!context) {
    throw new Error("useTitleDetailOverlay must be used inside TitleDetailOverlayProvider");
  }
  return context;
}

/** Soft lookup for optional wiring (e.g. source-scanned helpers). */
export function useTitleDetailOverlayOptional() {
  return useContext(TitleDetailOverlayContext);
}
