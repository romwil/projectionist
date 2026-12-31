import { useEffect, useSyncExternalStore } from "react";
import { useBulkProgressState } from "./BulkActionProgress";
import { getServerState, subscribeServerState } from "../lib/serverHealth";
import {
  applyBrandMotionAttributes,
  applyReducedMotionAttribute,
  getBrandMotionState,
  getReducedMotionSnapshot,
  setBrandBusySource,
  setBrandOfflineSource,
  subscribeBrandMotion,
  subscribeReducedMotion,
} from "../lib/brandMotion";

/**
 * Syncs client-side activity (bulk jobs + BellMenu running jobs/tasks) and
 * reachability (navigator.onLine + serverHealth) onto `html[data-busy]` and
 * `html[data-offline]` for Brand v2 living-reels motion.
 */
export default function BrandMotionSync() {
  const bulk = useBulkProgressState();
  const serverState = useSyncExternalStore(subscribeServerState, getServerState, getServerState);
  const motion = useSyncExternalStore(
    subscribeBrandMotion,
    getBrandMotionState,
    getBrandMotionState,
  );
  const reducedMotion = useSyncExternalStore(
    subscribeReducedMotion,
    getReducedMotionSnapshot,
    () => false,
  );

  const bulkRunning = bulk.active?.state === "running";
  useEffect(() => {
    setBrandBusySource("bulk", bulkRunning);
    return () => setBrandBusySource("bulk", false);
  }, [bulkRunning]);

  useEffect(() => {
    setBrandOfflineSource("server-health", serverState === "down");
    return () => setBrandOfflineSource("server-health", false);
  }, [serverState]);

  useEffect(() => {
    if (typeof window === "undefined") return undefined;
    const syncOnline = () => {
      setBrandOfflineSource(
        "navigator",
        typeof navigator !== "undefined" && navigator.onLine === false,
      );
    };
    syncOnline();
    window.addEventListener("online", syncOnline);
    window.addEventListener("offline", syncOnline);
    return () => {
      window.removeEventListener("online", syncOnline);
      window.removeEventListener("offline", syncOnline);
      setBrandOfflineSource("navigator", false);
    };
  }, []);

  useEffect(() => {
    if (typeof document === "undefined") return;
    applyBrandMotionAttributes(document.documentElement, motion);
  }, [motion]);

  useEffect(() => {
    if (typeof document === "undefined") return;
    applyReducedMotionAttribute(document.documentElement, reducedMotion);
  }, [reducedMotion]);

  return null;
}
