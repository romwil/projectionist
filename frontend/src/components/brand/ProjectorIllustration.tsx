import { useId, useMemo } from "react";
import illustration from "../../assets/brand/projector-illustration.svg?raw";

export type ProjectorIllustrationProps = {
  className?: string;
  width?: number;
  /**
   * Use the heavier auth/sign-in stroke weight (hides hairline .s05 and thickens
   * primary contours so the blueprint reads cleanly at 440 px).
   */
  auth?: boolean;
};

/**
 * The Brand v2 blueprint booth-projector hero illustration
 * (design/brand/projector-illustration.svg), inlined so --pj-* tokens colour
 * every line/fill and CSS drives the living reels (.reel), film path (.film),
 * and lamp (.lensring/.beam) from html[data-busy], html[data-offline], and
 * prefers-reduced-motion.
 */
export default function ProjectorIllustration({
  className = "",
  width = 220,
  auth = false,
}: ProjectorIllustrationProps) {
  const uid = useId().replace(/:/g, "");

  const markup = useMemo(() => {
    const scope = `pi-${uid}`;
    return illustration
      .replace(/<style>[\s\S]*?<\/style>/, `<style>.brand-illustration.${scope} .ht{fill:url(#hatch-${uid})}</style>`)
      .replace('class="brand-illustration"', `class="brand-illustration ${scope}"`)
      .replaceAll('id="bpBeam"', `id="bpBeam-${uid}"`)
      .replaceAll("url(#bpBeam)", `url(#bpBeam-${uid})`)
      .replaceAll('id="bpBlur"', `id="bpBlur-${uid}"`)
      .replaceAll("url(#bpBlur)", `url(#bpBlur-${uid})`)
      .replaceAll('id="hatch"', `id="hatch-${uid}"`)
      .replaceAll("url(#hatch)", `url(#hatch-${uid})`)
      .replaceAll('id="reelTop"', `id="reelTop-${uid}"`)
      .replaceAll('id="reelBot"', `id="reelBot-${uid}"`)
      .replaceAll('id="reelTopWin"', `id="reelTopWin-${uid}"`)
      .replaceAll("url(#reelTopWin)", `url(#reelTopWin-${uid})`)
      .replaceAll('id="reelBotWin"', `id="reelBotWin-${uid}"`)
      .replaceAll("url(#reelBotWin)", `url(#reelBotWin-${uid})`);
  }, [uid]);

  const classes = ["projector-illustration"];
  if (auth) classes.push("auth");
  if (className) classes.push(className);

  return (
    <span
      className={classes.join(" ")}
      style={{ display: "inline-block", width, lineHeight: 0 }}
      aria-hidden="true"
      data-testid="projector-illustration"
      data-auth={auth ? "true" : undefined}
      dangerouslySetInnerHTML={{ __html: markup }}
    />
  );
}
