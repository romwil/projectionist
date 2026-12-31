import {
  formatCardShareFilename,
  type YearInReviewShareCardData,
} from "./yearInReview.js";

function readToken(style: CSSStyleDeclaration, name: string, fallbackVar?: string): string {
  const val = style.getPropertyValue(name).trim();
  if (val) return val;
  if (fallbackVar) {
    const fb = style.getPropertyValue(fallbackVar).trim();
    if (fb) return fb;
  }
  return "";
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
) {
  const r = Math.min(radius, width / 2, height / 2);
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + width, y, x + width, y + height, r);
  ctx.arcTo(x + width, y + height, x, y + height, r);
  ctx.arcTo(x, y + height, x, y, r);
  ctx.arcTo(x, y, x + width, y, r);
  ctx.closePath();
}

function wrapLines(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number,
  maxLines: number,
): string[] {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const lines: string[] = [];
  let current = words[0];
  for (let i = 1; i < words.length; i += 1) {
    const candidate = `${current} ${words[i]}`;
    if (ctx.measureText(candidate).width <= maxWidth) {
      current = candidate;
    } else {
      lines.push(current);
      current = words[i];
      if (lines.length >= maxLines - 1) break;
    }
  }
  lines.push(current);
  return lines.slice(0, maxLines);
}

/**
 * Render the active Year in Review card cleanly to a downloadable 1200×675 PNG.
 * All palette colors are read dynamically from CSS custom properties on `:root`
 * so the exported image reflects the viewer's active theme with zero color literals.
 */
export async function exportYearInReviewCardPng(
  data: YearInReviewShareCardData,
): Promise<{ ok: boolean; filename: string }> {
  const filename = formatCardShareFilename(data.year, data.cardIndex);
  if (typeof document === "undefined" || typeof window === "undefined") {
    return { ok: false, filename };
  }

  const canvas = document.createElement("canvas");
  const width = 1200;
  const height = 675;
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return { ok: false, filename };

  const rootStyle = window.getComputedStyle(document.documentElement);
  const bg = readToken(rootStyle, "--bg");
  const surface = readToken(rootStyle, "--surface", "--bg");
  const surface2 = readToken(rootStyle, "--surface-2", "--surface");
  const border = readToken(rootStyle, "--border-subtle", "--border");
  const text = readToken(rootStyle, "--text");
  const muted = readToken(rootStyle, "--muted", "--text");
  const accent = readToken(rootStyle, "--accent");
  const accentInk = readToken(rootStyle, "--accent-ink", "--accent");
  const fontDisplay =
    readToken(rootStyle, "--pj-font-display", "--font-display") ||
    '"Big Shoulders Display", "Arial Narrow", sans-serif';
  const fontBody =
    readToken(rootStyle, "--pj-font-ui", "--font-body") || '"Instrument Sans", system-ui, sans-serif';
  const fontVoice = readToken(rootStyle, "--pj-font-voice") || "Georgia, serif";
  const voiceFace = fontVoice.split(",")[0]?.trim() || "Georgia";
  if (document.fonts?.load) {
    try {
      await document.fonts.load(`italic 22px ${voiceFace}`);
    } catch {
      // Draw with Georgia if the voice face is missing.
    }
  }

  // Background + subtle warm projector wash
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, width, height);

  ctx.save();
  ctx.globalAlpha = 0.22;
  const grad = ctx.createRadialGradient(width * 0.8, height * 0.1, 20, width * 0.8, height * 0.1, 620);
  grad.addColorStop(0, accent);
  grad.addColorStop(1, bg);
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, width, height);
  ctx.restore();

  const padX = 72;
  const padY = 56;

  // Header brand + meta
  ctx.fillStyle = accent;
  ctx.beginPath();
  ctx.arc(padX + 10, padY + 10, 9, 0, Math.PI * 2);
  ctx.fill();

  ctx.fillStyle = text;
  ctx.font = `600 20px ${fontDisplay}`;
  ctx.fillText("Projectionist", padX + 30, padY + 17);

  ctx.fillStyle = muted;
  ctx.font = `500 15px ${fontBody}`;
  const metaText = `${data.year} · ${data.memberName} · ${data.cardIndex + 1} of ${data.totalCards}`;
  const metaWidth = ctx.measureText(metaText).width;
  ctx.fillText(metaText, width - padX - metaWidth, padY + 16);

  // Eyebrow
  ctx.fillStyle = accentInk;
  ctx.font = `700 13px ${fontBody}`;
  ctx.fillText(data.eyebrow.toUpperCase(), padX, padY + 84);

  // Two-line display headline
  ctx.fillStyle = text;
  ctx.font = `600 72px ${fontDisplay}`;
  const line1 = wrapLines(ctx, data.headline, width - padX * 2, 1)[0] || data.headline;
  ctx.fillText(line1, padX, padY + 162);

  ctx.fillStyle = accentInk;
  ctx.font = `italic 600 66px ${fontDisplay}`;
  const line2 = wrapLines(ctx, data.headlineAccent, width - padX * 2, 1)[0] || data.headlineAccent;
  ctx.fillText(line2, padX, padY + 234);

  // Stat tiles row (up to 4)
  const tiles = data.stats.slice(0, 4);
  if (tiles.length > 0) {
    const gap = 16;
    const totalW = width - padX * 2;
    const tileW = (totalW - gap * (tiles.length - 1)) / tiles.length;
    const tileY = padY + 276;
    const tileH = 112;

    tiles.forEach((stat, idx) => {
      const tx = padX + idx * (tileW + gap);
      drawRoundedRect(ctx, tx, tileY, tileW, tileH, 14);
      ctx.fillStyle = surface;
      ctx.fill();
      ctx.strokeStyle = border;
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.fillStyle = text;
      ctx.font = `600 34px ${fontBody}`;
      const valText = wrapLines(ctx, stat.value, tileW - 36, 1)[0] || stat.value;
      ctx.fillText(valText, tx + 20, tileY + 54);

      ctx.fillStyle = muted;
      ctx.font = `500 14px ${fontBody}`;
      const labelText = wrapLines(ctx, stat.label, tileW - 36, 1)[0] || stat.label;
      ctx.fillText(labelText, tx + 20, tileY + 86);
    });
  }

  // Quote / editorial line
  if (data.quote) {
    ctx.fillStyle = text;
    ctx.font = `italic 22px ${fontVoice}`;
    const qLines = wrapLines(
      ctx,
      data.attribution ? `“${data.quote}”` : data.quote,
      width - padX * 2,
      3,
    );
    qLines.forEach((line, idx) => {
      ctx.fillText(line, padX, padY + 444 + idx * 32);
    });
    if (data.attribution) {
      ctx.fillStyle = muted;
      ctx.font = `500 16px ${fontBody}`;
      ctx.fillText(data.attribution, padX, padY + 444 + qLines.length * 32 + 4);
    }
  }

  // Bottom progress dashes
  const dashY = height - 42;
  for (let i = 0; i < data.totalCards; i += 1) {
    drawRoundedRect(ctx, padX + i * 38, dashY, 30, 4, 2);
    ctx.fillStyle = i === data.cardIndex ? accent : surface2;
    ctx.fill();
  }

  const blob = await new Promise<Blob | null>((resolve) => {
    try {
      canvas.toBlob((result) => resolve(result), "image/png");
    } catch {
      resolve(null);
    }
  });

  if (blob && typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
    return { ok: true, filename };
  }

  try {
    const dataUrl = canvas.toDataURL("image/png");
    const link = document.createElement("a");
    link.href = dataUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    return { ok: true, filename };
  } catch {
    return { ok: false, filename };
  }
}
