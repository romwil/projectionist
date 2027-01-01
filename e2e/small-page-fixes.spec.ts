import { expect, test } from "@playwright/test";

for (const [width, height] of [
  [390, 844],
  [1440, 900],
]) {
  test(`Privacy fits the page at ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto("/privacy");
    const article = page.getByTestId("privacy-content");
    await expect(article.locator("table").first()).toBeVisible();
    const edges = await page.evaluate(() => {
      const box = (el: Element) => el.getBoundingClientRect();
      const links = [...document.querySelectorAll(".privacy-jump-nav a")].map(box);
      return {
        page: document.documentElement.clientWidth,
        scroll: document.documentElement.scrollWidth,
        text: Math.max(...[...document.querySelectorAll(".privacy-prose > p")].map((p) => box(p).right)),
        gap: links[1].left - links[0].right,
      };
    });
    expect(edges.scroll).toBeLessThanOrEqual(edges.page);
    expect(edges.text).toBeLessThanOrEqual(edges.page);
    expect(edges.gap).toBeGreaterThan(4);
  });
}

test("Live has one main landmark", async ({ page }) => {
  await page.goto("/live");
  await expect(page.getByTestId("live-page")).toBeVisible();
  await expect(page.getByRole("main")).toHaveCount(1);
});

test("Inbox has one Inbox title", async ({ page }) => {
  await page.goto("/inbox");
  await expect(page.getByTestId("inbox-status")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Inbox", exact: true })).toHaveCount(1);
});
