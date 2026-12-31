import type { MouseEventHandler } from "react";
import { Link, useLocation } from "react-router-dom";
import { shouldOpenTitleOverlayClick } from "../lib/titleDetailDrawer.js";
import { titleDetailTo, withRec } from "../lib/titleLinks.js";
import { useTitleDetailOverlayOptional } from "./TitleDetailOverlayProvider";

type TitleDetailLinkProps = {
  item?: unknown;
  className?: string;
  children?: React.ReactNode;
  onClick?: MouseEventHandler<HTMLAnchorElement>;
  replaceOverlayItem?: unknown;
  /** The curator's answer this title came from, ``chat:<message id>``. */
  rec?: string;
} & Omit<React.ComponentProps<typeof Link>, "to" | "onClick" | "className" | "children">;

/**
 * Title detail link that opens the in-place overlay on a plain click.
 * Modified clicks (cmd/ctrl/shift/middle) still navigate to the full page with
 * return-to state for contextual back.
 */
export default function TitleDetailLink({
  item,
  className,
  children,
  onClick,
  replaceOverlayItem,
  rec = "",
  ...rest
}: TitleDetailLinkProps) {
  const location = useLocation();
  const overlay = useTitleDetailOverlayOptional();
  const to = titleDetailTo((item as any), location);
  if (!to) {
    return children;
  }
  if (rec) to.search = withRec(`${to.pathname}${to.search}`, rec).slice(to.pathname.length);

  return (
    <Link
      to={to}
      className={className}
      onClick={(event) => {
        onClick?.(event);
        if (event.defaultPrevented) return;
        if (!overlay || !shouldOpenTitleOverlayClick(event)) return;
        const opened = overlay.openTitleDetail(replaceOverlayItem || item, {
          triggerEl: event.currentTarget,
          rec,
        });
        if (opened) event.preventDefault();
      }}
      {...rest}
    >
      {children}
    </Link>
  );
}
