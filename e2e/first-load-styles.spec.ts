import { expect, test } from "@playwright/test";
import { mockCuratorApis, resetMockCertifications } from "./fixtures/api-mocks";

// Player and admin styles load with their own pages. A rule other pages use
// must stay in the first load.

test.beforeEach(async ({ page }) => {
  resetMockCertifications();
  await mockCuratorApis(page);
});

test("screen-reader text stays hidden on a page without the player", async ({ page }) => {
  await page.goto("/explore");
  await expect(page.getByTestId("route-announcer")).toBeAttached();
  const style = await page.evaluate(() => {
    const label = document.createElement("span");
    label.className = "visually-hidden";
    label.textContent = "Weight for a taste";
    document.body.append(label);
    const { position, width, overflow } = getComputedStyle(label);
    return { position, width, overflow };
  });
  expect(style).toEqual({ position: "absolute", width: "1px", overflow: "hidden" });
});
