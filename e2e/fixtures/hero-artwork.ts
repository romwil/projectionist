import { deflateSync, crc32 } from "node:zlib";
import { expect, type Page } from "@playwright/test";

/** A plain PNG in one grey: the hardest artwork to read dark text on is black. */
export function plainPng(grey: number): Buffer {
  const chunk = (type: string, data: Buffer) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const out = Buffer.alloc(body.length + 8);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), body.length + 4);
    return out;
  };
  const head = Buffer.alloc(13);
  head.writeUInt32BE(16, 0);
  head.writeUInt32BE(9, 4);
  head[8] = 8; // bits, then colour type 0 (grey)
  const row = Buffer.concat([Buffer.from([0]), Buffer.alloc(16, grey)]);
  const rows = Buffer.concat(Array.from({ length: 9 }, () => row));
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk("IHDR", head),
    chunk("IDAT", deflateSync(rows)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

/**
 * On black artwork, every word of the hero reads at 4.5:1 (3:1 when large), and at `picture`
 * (a point as shares of the hero's size) the artwork itself shows.
 */
export async function expectHeroArtwork(page: Page, heroSelector: string, picture: { x: number; y: number }) {
  await expect
    .poll(() =>
      page.evaluate(
        (sel) => (document.querySelector(`${sel} img[class*="backdrop"]`) as HTMLImageElement | null)?.naturalWidth || 0,
        heroSelector,
      ),
    )
    .toBeGreaterThan(0);
  const words = await page.evaluate((sel) => {
    const hero = document.querySelector(sel)!;
    const walker = document.createTreeWalker(hero, NodeFilter.SHOW_TEXT);
    const out: { text: string; color: string; large: boolean; x: number; y: number; w: number; h: number }[] = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement!;
      const text = node.textContent!.trim();
      if (!text || !parent.checkVisibility({ opacityProperty: true }) || parent.closest("button, a[class*=btn], [aria-hidden=true]")) continue;
      const style = getComputedStyle(parent);
      const range = document.createRange();
      range.selectNodeContents(node);
      for (const r of range.getClientRects()) {
        if (r.width < 2 || r.height < 2) continue;
        out.push({ text, color: style.color, large: parseFloat(style.fontSize) >= 24, x: r.x, y: r.y, w: r.width, h: r.height });
      }
    }
    return out;
  }, heroSelector);
  expect(words.length).toBeGreaterThan(1);
  await page.addStyleTag({ content: `${heroSelector} * { color: transparent !important; transition: none !important; }` });
  const shot = (await page.screenshot({ animations: "disabled" })).toString("base64");
  const result = await page.evaluate(
    async ({ shot, words, sel, picture }) => {
      const img = new Image();
      img.src = `data:image/png;base64,${shot}`;
      await img.decode();
      const canvas = document.createElement("canvas");
      canvas.width = img.width;
      canvas.height = img.height;
      const ctx = canvas.getContext("2d")!;
      ctx.drawImage(img, 0, 0);
      const scale = img.width / window.innerWidth;
      const lum = (r: number, g: number, b: number) => {
        const [x, y, z] = [r, g, b].map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
        return 0.2126 * x + 0.7152 * y + 0.0722 * z;
      };
      const at = (x: number, y: number) => {
        const [r, g, b] = ctx.getImageData(Math.round(x * scale), Math.round(y * scale), 1, 1).data;
        return lum(r, g, b);
      };
      const ratio = (a: number, b: number) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      const poor: string[] = [];
      for (const w of words) {
        const ink = lum(...(w.color.match(/[\d.]+/g)!.slice(0, 3).map(Number) as [number, number, number]));
        let worst = 99;
        for (const fx of [0.01, 0.25, 0.5, 0.75, 0.99])
          for (const fy of [0.05, 0.5, 0.95]) worst = Math.min(worst, ratio(ink, at(w.x + w.w * fx, w.y + w.h * fy)));
        if (worst < (w.large ? 3 : 4.5)) poor.push(`${w.text}: ${worst.toFixed(2)}`);
      }
      const box = document.querySelector(sel)!.getBoundingClientRect();
      return { poor, picture: at(box.x + box.width * picture.x, box.y + box.height * picture.y) };
    },
    { shot, words, sel: heroSelector, picture },
  );
  expect(result.poor, "words that are hard to read on black artwork").toEqual([]);
  expect(result.picture, "the artwork is washed out").toBeLessThan(0.05);
}
