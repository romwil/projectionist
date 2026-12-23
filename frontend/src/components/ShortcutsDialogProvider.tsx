import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { isShortcutsHelpKey } from "../lib/shortcutsKeymap";
import KeyboardHelpModal from "./KeyboardHelpModal";

type ShortcutsDialogContextValue = {
  open: boolean;
  openShortcutsDialog: () => void;
  closeShortcutsDialog: () => void;
};

const ShortcutsDialogContext = createContext<ShortcutsDialogContextValue>({
  open: false,
  openShortcutsDialog: () => {},
  closeShortcutsDialog: () => {},
});

export function useShortcutsDialog(): ShortcutsDialogContextValue {
  return useContext(ShortcutsDialogContext);
}

/**
 * App-wide listener for `?` that opens the shared Keyboard Shortcuts dialog
 * from any route (Explore, Library, Search, Watch, Live, Settings, Help, Chat)
 * whenever focus is not in an editable field.
 */
export function ShortcutsDialogProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);

  const openShortcutsDialog = useCallback(() => setOpen(true), []);
  const closeShortcutsDialog = useCallback(() => setOpen(false), []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!isShortcutsHelpKey(event)) return;
      event.preventDefault();
      setOpen((prev) => !prev);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const value = useMemo(
    () => ({ open, openShortcutsDialog, closeShortcutsDialog }),
    [open, openShortcutsDialog, closeShortcutsDialog],
  );

  return (
    <ShortcutsDialogContext.Provider value={value}>
      {children}
      <KeyboardHelpModal open={open} onClose={closeShortcutsDialog} />
    </ShortcutsDialogContext.Provider>
  );
}
