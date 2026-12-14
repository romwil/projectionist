import { expect, test } from "@playwright/test";
import { mockCuratorApis, mockFeatures, resetMockCertifications } from "./fixtures/api-mocks";

test.describe("Brand v2 marks, icons, and living motion", () => {
  test("index.html favicon links and manifest icons all resolve with 200", async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {});
    await page.goto("/explore");
    await expect(page.getByTestId("projectionist-brand")).toBeVisible();

    const headLinks = await page.evaluate(() => {
      const iconLinks = Array.from(document.querySelectorAll('link[rel="icon"], link[rel="apple-touch-icon"]')).map(
        (el) => ({
          rel: el.getAttribute("rel"),
          sizes: el.getAttribute("sizes"),
          type: el.getAttribute("type"),
          href: el.getAttribute("href"),
        }),
      );
      const manifestHref = document.querySelector('link[rel="manifest"]')?.getAttribute("href") ?? null;
      return { iconLinks, manifestHref };
    });

    const hrefs = headLinks.iconLinks.map((link) => link.href);
    expect(hrefs).toContain("/favicon.svg");
    expect(hrefs).toContain("/favicon-48.png");
    expect(hrefs).toContain("/favicon-32.png");
    expect(hrefs).toContain("/favicon-16.png");
    expect(hrefs).toContain("/apple-touch-icon.png");
    expect(headLinks.manifestHref).toBe("/manifest.webmanifest");

    for (const href of hrefs) {
      expect(href).toBeTruthy();
      const resp = await page.request.get(href as string);
      expect(resp.status(), `${href} should return 200`).toBe(200);
    }

    const manifestResp = await page.request.get("/manifest.webmanifest");
    expect(manifestResp.status()).toBe(200);
    const manifest = await manifestResp.json();
    expect(manifest.theme_color).toBe("#15110e");
    expect(manifest.background_color).toBe("#15110e");
    expect(Array.isArray(manifest.icons)).toBe(true);
    expect(manifest.icons.length).toBeGreaterThanOrEqual(4);

    for (const icon of manifest.icons) {
      const iconResp = await page.request.get(icon.src);
      expect(iconResp.status(), `manifest icon ${icon.src} should return 200`).toBe(200);
    }
  });

  test("top-bar lockup uses 28px solid stacked-reels mark, uppercase Big Shoulders wordmark, and hides wordmark below 600px", async ({
    page,
  }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {});

    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/explore");
    const brand = page.getByTestId("projectionist-brand");
    await expect(brand).toBeVisible();

    const lamp = brand.getByTestId("projectionist-brand-lamp");
    const wordmark = brand.locator(".projectionist-brand-wordmark");
    await expect(wordmark).toBeVisible();

    const desktopMetrics = await brand.evaluate((el) => {
      const mark = el.querySelector(".brand-mark") as HTMLElement | null;
      const svg = el.querySelector("svg.brand-mark-small");
      const wm = el.querySelector(".projectionist-brand-wordmark") as HTMLElement | null;
      const wmStyle = wm ? getComputedStyle(wm) : null;
      const markBox = mark?.getBoundingClientRect();
      return {
        markWidth: markBox ? Math.round(markBox.width) : 0,
        markHeight: markBox ? Math.round(markBox.height) : 0,
        hasSmallMark: Boolean(svg),
        hasSpinningReel: Boolean(svg?.querySelector(".reel")),
        wordmarkTransform: wmStyle?.textTransform,
        wordmarkFont: wmStyle?.fontFamily,
      };
    });

    expect(desktopMetrics.markWidth).toBe(28);
    expect(desktopMetrics.markHeight).toBe(28);
    expect(desktopMetrics.hasSmallMark).toBe(true);
    expect(desktopMetrics.hasSpinningReel).toBe(false);
    expect(desktopMetrics.wordmarkTransform).toBe("uppercase");
    expect(desktopMetrics.wordmarkFont).toContain("Big Shoulders Display");

    // Below 600px, wordmark drops while the 28px mark stays visible.
    await page.setViewportSize({ width: 520, height: 800 });
    await expect(lamp).toBeVisible();
    await expect(wordmark).toBeHidden();
  });

  test("blueprint projector renders on login (auth weight) and 404, speeds up on busy, pauses on offline and reduced motion", async ({
    page,
  }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { multi_user_enabled: true });
    await page.route("**/api/auth/me", (route) =>
      route.fulfill({ status: 401, contentType: "application/json", body: JSON.stringify({ detail: "Not signed in" }) }),
    );

    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/login");

    const authArt = page.getByTestId("projector-illustration");
    await expect(authArt).toBeVisible();
    await expect(authArt).toHaveAttribute("data-auth", "true");

    // Auth weight hides hairline .s05 and animates reels/film at idle speeds.
    const idleMotion = await authArt.evaluate((el) => {
      const s05 = el.querySelector(".s05");
      const topReel = el.querySelector(".reel-top");
      const botReel = el.querySelector(".reel-bot");
      const film = el.querySelector(".film");
      return {
        s05Display: s05 ? getComputedStyle(s05).display : null,
        topReelAnim: topReel ? getComputedStyle(topReel).animationName : null,
        topReelDur: topReel ? getComputedStyle(topReel).animationDuration : null,
        botReelDur: botReel ? getComputedStyle(botReel).animationDuration : null,
        filmAnim: film ? getComputedStyle(film).animationName : null,
        filmDur: film ? getComputedStyle(film).animationDuration : null,
      };
    });

    expect(idleMotion.s05Display).toBe("none");
    expect(idleMotion.topReelAnim).toBe("pj-reel-spin");
    expect(idleMotion.topReelDur).toBe("40s");
    expect(idleMotion.botReelDur).toBe("28s");
    expect(idleMotion.filmAnim).toBe("pj-film-feed");
    expect(idleMotion.filmDur).toBe("4s");

    // html[data-busy="true"] switches reels to 6s / 4.2s and film to 0.9s.
    await page.evaluate(() => document.documentElement.setAttribute("data-busy", "true"));
    const busyMotion = await authArt.evaluate((el) => {
      const topReel = el.querySelector(".reel-top");
      const botReel = el.querySelector(".reel-bot");
      const film = el.querySelector(".film");
      return {
        topReelDur: topReel ? getComputedStyle(topReel).animationDuration : null,
        botReelDur: botReel ? getComputedStyle(botReel).animationDuration : null,
        filmDur: film ? getComputedStyle(film).animationDuration : null,
      };
    });
    expect(busyMotion.topReelDur).toBe("6s");
    expect(busyMotion.botReelDur).toBe("4.2s");
    expect(busyMotion.filmDur).toBe("0.9s");

    // html[data-offline="true"] dims lamp to 40% and stops reels/film.
    await page.evaluate(() => {
      document.documentElement.removeAttribute("data-busy");
      document.documentElement.setAttribute("data-offline", "true");
    });
    const offlineMotion = await authArt.evaluate((el) => {
      const topReel = el.querySelector(".reel-top");
      const film = el.querySelector(".film");
      const lamp = el.querySelector(".fx-lamp");
      return {
        topReelAnim: topReel ? getComputedStyle(topReel).animationName : null,
        filmAnim: film ? getComputedStyle(film).animationName : null,
        lampAnim: lamp ? getComputedStyle(lamp).animationName : null,
        lampOpacity: lamp ? getComputedStyle(lamp).opacity : null,
      };
    });
    expect(offlineMotion.topReelAnim).toBe("none");
    expect(offlineMotion.filmAnim).toBe("none");
    expect(offlineMotion.lampAnim).toBe("none");
    expect(Number(offlineMotion.lampOpacity)).toBeCloseTo(0.4, 1);

    // prefers-reduced-motion: reduce pauses every brand animation completely.
    await page.evaluate(() => document.documentElement.removeAttribute("data-offline"));
    await page.emulateMedia({ reducedMotion: "reduce" });
    const reducedMotion = await page.evaluate(() => {
      const art = document.querySelector('[data-testid="projector-illustration"]');
      const smallLamp = document.querySelector(".brand-lamp-svg .fx-lamp");
      const topReel = art?.querySelector(".reel-top");
      const film = art?.querySelector(".film");
      const artLamp = art?.querySelector(".fx-lamp");
      return {
        smallLampAnim: smallLamp ? getComputedStyle(smallLamp).animationName : null,
        topReelAnim: topReel ? getComputedStyle(topReel).animationName : null,
        filmAnim: film ? getComputedStyle(film).animationName : null,
        artLampAnim: artLamp ? getComputedStyle(artLamp).animationName : null,
      };
    });
    expect(reducedMotion.smallLampAnim).toBe("none");
    expect(reducedMotion.topReelAnim).toBe("none");
    expect(reducedMotion.filmAnim).toBe("none");
    expect(reducedMotion.artLampAnim).toBe("none");

    // 404 page renders non-auth blueprint projector (keeps hairline .s05 visible).
    await page.emulateMedia({ reducedMotion: "no-preference" });
    await page.goto("/this-page-does-not-exist-brand-v2");
    const notFoundArt = page.getByTestId("not-found-page").getByTestId("projector-illustration");
    await expect(notFoundArt).toBeVisible();
    await expect(notFoundArt).not.toHaveAttribute("data-auth", "true");
    const notFoundS05 = await notFoundArt.evaluate((el) => {
      const s05 = el.querySelector(".s05");
      return s05 ? getComputedStyle(s05).display : null;
    });
    expect(notFoundS05).not.toBe("none");
  });

  test("playback warm-up screen includes the blueprint projector illustration", async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, {});
    await page.route("**/api/library/playback/start", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          session_id: "s-brand-v2-warm",
          title: "[Title]",
          year: 1995,
          duration_ms: 120 * 60_000,
          poster_url: "",
          backdrop_url: "",
          master_url: "/api/library/playback/s-brand-v2-warm/never.m3u8",
          view_offset_ms: 0,
          step: "encoding_audio",
          state: "preparing",
        }),
      }),
    );
    await page.route("**/api/library/playback/s-brand-v2-warm/**", () => new Promise(() => {}));
    await page.route("**/api/playback/warmup-lines**", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ version: 1, general: ["threading the reel."], steps: {} }),
      }),
    );

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/watch/1");
    const warmup = page.getByTestId("warmup-screen");
    await expect(warmup).toBeVisible({ timeout: 15_000 });
    await expect(warmup.getByTestId("projector-illustration")).toBeVisible();
  });

  test("BellMenu running activity drives html[data-busy] without calling /api/activity", async ({ page }) => {
    resetMockCertifications();
    await mockCuratorApis(page);
    await mockFeatures(page, { multi_user_enabled: false });

    const activityRequests: string[] = [];
    page.on("request", (req) => {
      if (req.url().includes("/api/activity")) activityRequests.push(req.url());
    });

    await page.route("**/api/jobs", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([
          {
            id: "sync-1",
            job_type: "library_sync",
            status: "running",
            progress: { percent: 45, phase: "Scanning" },
          },
        ]),
      }),
    );
    await page.route("**/api/admin/tasks", (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ items: [] }),
      }),
    );

    await page.goto("/explore");
    await expect(page.getByTestId("topbar-inbox-button")).toBeVisible();
    await expect(page.locator("html")).not.toHaveAttribute("data-busy", "true");

    // Open bell so BellMenu fetches listJobs/listScheduledTasks -> sees running job -> sets html[data-busy="true"].
    await page.getByTestId("topbar-inbox-button").click();
    await expect(page.getByTestId("bell-panel")).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-busy", "true");
    expect(activityRequests).toEqual([]);
  });
});
