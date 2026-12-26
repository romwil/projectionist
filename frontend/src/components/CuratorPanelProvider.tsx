import {
  Suspense,
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useLocation } from "react-router-dom";
import type { CuratorPanelContext } from "../lib/curatorPanel";
import { lazyPage } from "../lib/lazyPage";
import { prefetchWhenIdle } from "../lib/prefetchWhenIdle";

// Lazy so the panel and its Markdown renderer stay out of the entry chunk until someone asks.
const loadCuratorPanel = () => import("./CuratorPanel");
const CuratorPanel = lazyPage(loadCuratorPanel);

export type OpenCuratorPanelOptions = {
  context?: CuratorPanelContext | null;
  prefill?: string;
};

export type CuratorPanelController = {
  open: boolean;
  /** Active context shown in the panel (explicit override, or current page context). */
  context: CuratorPanelContext | null;
  openCuratorPanel: (arg?: OpenCuratorPanelOptions | CuratorPanelContext | null) => void;
  closeCuratorPanel: () => void;
  toggleCuratorPanel: (arg?: OpenCuratorPanelOptions | CuratorPanelContext | null) => void;
  setPageContext: (ctx: CuratorPanelContext | null) => void;
  clearContext: () => void;
  pendingPrefill: string | null;
  clearPrefill: () => void;
};

const NOOP = () => {};

const DEFAULT_VALUE: CuratorPanelController = {
  open: false,
  context: null,
  openCuratorPanel: NOOP,
  closeCuratorPanel: NOOP,
  toggleCuratorPanel: NOOP,
  setPageContext: NOOP,
  clearContext: NOOP,
  pendingPrefill: null,
  clearPrefill: NOOP,
};

const CuratorPanelStateContext = createContext<CuratorPanelController>(DEFAULT_VALUE);

function isContextObject(
  arg: OpenCuratorPanelOptions | CuratorPanelContext | null | undefined,
): arg is CuratorPanelContext {
  return Boolean(arg && typeof arg === "object" && "type" in arg && "id" in arg);
}

/**
 * Provides the global Ask-the-curator side panel state and renders the panel
 * overlay on top of any route (except `/chat`, which is already the full thread).
 */
export function CuratorPanelProvider({ children }: { children: ReactNode }) {
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [pageContext, setPageContextState] = useState<CuratorPanelContext | null>(null);
  const [overrideContext, setOverrideContext] = useState<CuratorPanelContext | null>(null);
  const [contextDismissed, setContextDismissed] = useState(false);
  const [pendingPrefill, setPendingPrefill] = useState<string | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  const isOnChatRoute =
    location.pathname === "/chat" || location.pathname.startsWith("/chat/");

  useEffect(() => prefetchWhenIdle(loadCuratorPanel), []);

  // Close the overlay if the user navigates to full-page /chat.
  useEffect(() => {
    if (isOnChatRoute && open) {
      setOpen(false);
    }
  }, [isOnChatRoute, open]);

  // Reset manual dismissal when the route changes so the new page's context applies.
  useEffect(() => {
    setContextDismissed(false);
    setOverrideContext(null);
  }, [location.pathname, location.search]);

  const setPageContext = useCallback((ctx: CuratorPanelContext | null) => {
    setPageContextState(ctx);
    if (ctx) {
      setContextDismissed(false);
    }
  }, []);

  const restoreFocus = useCallback(() => {
    const target = previousFocusRef.current;
    previousFocusRef.current = null;
    if (target && target.isConnected && typeof target.focus === "function") {
      window.requestAnimationFrame(() => {
        if (target.isConnected) target.focus();
      });
    }
  }, []);

  const openCuratorPanel = useCallback(
    (arg?: OpenCuratorPanelOptions | CuratorPanelContext | null) => {
      if (!open && document.activeElement instanceof HTMLElement) {
        previousFocusRef.current = document.activeElement;
      }
      if (isContextObject(arg)) {
        setOverrideContext(arg);
        setContextDismissed(false);
      } else if (arg && typeof arg === "object") {
        if ("context" in arg) {
          setOverrideContext(arg.context ?? null);
          setContextDismissed(false);
        }
        if (typeof arg.prefill === "string" && arg.prefill.trim()) {
          setPendingPrefill(arg.prefill.trim());
        }
      }
      setOpen(true);
    },
    [open],
  );

  const closeCuratorPanel = useCallback(() => {
    setOpen(false);
    restoreFocus();
  }, [restoreFocus]);

  const toggleCuratorPanel = useCallback(
    (arg?: OpenCuratorPanelOptions | CuratorPanelContext | null) => {
      if (open) {
        closeCuratorPanel();
      } else {
        openCuratorPanel(arg);
      }
    },
    [open, closeCuratorPanel, openCuratorPanel],
  );

  const clearContext = useCallback(() => {
    setOverrideContext(null);
    setContextDismissed(true);
  }, []);

  const clearPrefill = useCallback(() => {
    setPendingPrefill(null);
  }, []);

  const effectiveContext = contextDismissed ? null : overrideContext ?? pageContext;

  const value = useMemo<CuratorPanelController>(
    () => ({
      open,
      context: effectiveContext,
      openCuratorPanel,
      closeCuratorPanel,
      toggleCuratorPanel,
      setPageContext,
      clearContext,
      pendingPrefill,
      clearPrefill,
    }),
    [
      open,
      effectiveContext,
      openCuratorPanel,
      closeCuratorPanel,
      toggleCuratorPanel,
      setPageContext,
      clearContext,
      pendingPrefill,
      clearPrefill,
    ],
  );

  return (
    <CuratorPanelStateContext.Provider value={value}>
      {children}
      {open && !isOnChatRoute ? (
        <Suspense fallback={null}>
          <CuratorPanel />
        </Suspense>
      ) : null}
    </CuratorPanelStateContext.Provider>
  );
}

export function useCuratorPanel(): CuratorPanelController {
  return useContext(CuratorPanelStateContext);
}

/**
 * Registers the current page's item context (title, person, channel, episode)
 * with the curator side panel while mounted, clearing on unmount.
 */
export function useCuratorPageContext(ctx: CuratorPanelContext | null) {
  const { setPageContext } = useCuratorPanel();
  const type = ctx?.type;
  const id = ctx?.id;
  const title = ctx?.title;
  const year = ctx?.year;
  const position_s = ctx?.position_s;

  useEffect(() => {
    if (!type || !id) {
      setPageContext(null);
      return;
    }
    setPageContext({ type, id, title, year, position_s });
    return () => setPageContext(null);
  }, [setPageContext, type, id, title, year, position_s]);
}
