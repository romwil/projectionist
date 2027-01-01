import { useState, type ReactNode } from "react";

type ThumbProps = {
  src?: string | null;
  alt?: string;
  className?: string;
  /** What to show when there is no picture, or it won't load. */
  children?: ReactNode;
};

/** A small picture. Titles you don't own have an address before we know whether there is a picture. */
export default function Thumb({ src, alt = "", className, children = null }: ThumbProps) {
  const [failed, setFailed] = useState("");
  const art = String(src || "");
  if (!art || failed === art) return <>{children}</>;
  return <img src={art} alt={alt} className={className} loading="lazy" onError={() => setFailed(art)} />;
}
