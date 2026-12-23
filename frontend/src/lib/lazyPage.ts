import { lazy, type ComponentType, type LazyExoticComponent } from "react";
import { loadWhenOnline } from "./loadWhenOnline";

/** `React.lazy` that survives losing the connection while the code downloads. */
export function lazyPage<T extends ComponentType<any>>(
  load: () => Promise<{ default: T }>,
): LazyExoticComponent<T> {
  return lazy(() => loadWhenOnline(load));
}
