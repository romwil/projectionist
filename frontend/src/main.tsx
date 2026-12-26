import React from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import AppRoutes from "./AppRoutes";
import { BulkActionProgressProvider } from "./components/BulkActionProgress";
import { CuratorPanelProvider } from "./components/CuratorPanelProvider";
import { ShortcutsDialogProvider } from "./components/ShortcutsDialogProvider";
import { TitleDetailOverlayProvider } from "./components/TitleDetailOverlayProvider";
import ToastStack from "./components/ToastStack";
import BackSoonScreen from "./components/BackSoonScreen";
import BrandMotionSync from "./components/BrandMotionSync";
import WhatsNewGate from "./components/WhatsNewGate";
import LiveStickyOsd from "./components/LiveStickyOsd";
import InAppPlaybackHost from "./components/theater/InAppPlaybackHost";
import { reloadForMissingChunk } from "./lib/optionalChunk";
import "./styles.css";

if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { type: "module" }).catch(() => {
      // Install still works from the browser when the worker cannot register.
    });
  });
}

// After a new version rolls, an open tab still points at the old build's code
// chunks, which are gone, so the next lazy page fails to load. Reload once to
// pick up the new build (guarded so a real outage can't loop).
const CHUNK_RELOAD_KEY = "projectionist:chunk-reload-at";
window.addEventListener("vite:preloadError", (event) => {
  // Offline, a reload would swap the app for the browser's own error page.
  // lazyPage waits for the connection instead.
  if (navigator.onLine === false) return;
  const last = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY) || 0);
  if (Date.now() - last < 30_000) return;
  reloadForMissingChunk(event.payload, () => {
    sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()));
    event.preventDefault();
    window.location.reload();
  });
});

const rootEl = document.getElementById("root");
if (!rootEl) throw new Error("Missing #root");
createRoot(rootEl).render(
  <React.StrictMode>
    <BrowserRouter>
      <BulkActionProgressProvider>
        <TitleDetailOverlayProvider>
          <CuratorPanelProvider>
            <ShortcutsDialogProvider>
              <WhatsNewGate />
              <LiveStickyOsd />
              <AppRoutes />
              <InAppPlaybackHost />
              <ToastStack />
              <BackSoonScreen />
              <BrandMotionSync />
            </ShortcutsDialogProvider>
          </CuratorPanelProvider>
        </TitleDetailOverlayProvider>
      </BulkActionProgressProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
