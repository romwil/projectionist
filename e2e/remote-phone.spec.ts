import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const SAMPLE_POSTER =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="300" height="450"><rect width="300" height="450" fill="#2b2620"/><rect x="24" y="36" width="252" height="220" rx="8" fill="#5a4528"/></svg>',
  );

interface MockNowPlaying {
  title: string;
  rating_key: string;
  media_type: string;
  year: number | null;
  subtitle?: string | null;
  poster_url: string;
  position_ms: number;
  duration_ms: number;
  subtitles_on: boolean;
  volume: number;
  muted: boolean;
}

interface MockRoom {
  id: string;
  name: string;
  kind: string;
  status: "playing" | "paused" | "idle" | "offline";
  session_id: string | null;
  started_by: string | null;
  can_control: boolean;
  now_playing: MockNowPlaying | null;
}

interface RemoteMockState {
  rooms: MockRoom[];
  pollCount: number;
  commands: Array<{ roomId: string; payload: Record<string, unknown> }>;
}

function makeDefaultRooms(): MockRoom[] {
  return [
    {
      id: "room-living",
      name: "Living Room TV",
      kind: "tv",
      status: "playing",
      session_id: "sess-living",
      started_by: "Alex",
      can_control: true,
      now_playing: {
        title: "Harbor Light",
        rating_key: "movie-101",
        media_type: "movie",
        year: 1951,
        subtitle: null,
        poster_url: SAMPLE_POSTER,
        position_ms: 2_292_000, // 38:12
        duration_ms: 5_452_000, // 90:52 -> -52:40 remaining
        subtitles_on: false,
        volume: 80,
        muted: false,
      },
    },
    {
      id: "room-den",
      name: "Den TV",
      kind: "tv",
      status: "idle",
      session_id: null,
      started_by: null,
      can_control: false,
      now_playing: null,
    },
    {
      id: "room-study",
      name: "Study TV",
      kind: "tv",
      status: "playing",
      session_id: "sess-study",
      started_by: "Alex",
      can_control: true,
      now_playing: {
        title: "Night Desk",
        rating_key: "ep-101",
        media_type: "episode",
        year: 2021,
        subtitle: "S01E01 · First Shift",
        poster_url: SAMPLE_POSTER,
        position_ms: 600_000,
        duration_ms: 2_700_000,
        subtitles_on: true,
        volume: 70,
        muted: false,
      },
    },
  ];
}

async function setupRemoteMocks(
  page: Page,
  opts: {
    theme?: "lights_down" | "lights_up";
    rooms?: MockRoom[];
    advanceOnPoll?: boolean;
  } = {},
): Promise<RemoteMockState> {
  const theme = opts.theme ?? "lights_down";
  const state: RemoteMockState = {
    rooms: opts.rooms ?? makeDefaultRooms(),
    pollCount: 0,
    commands: [],
  };

  await page.addInitScript((storedTheme: string) => {
    window.localStorage.setItem("projectionist.ui_theme", storedTheme);
    document.documentElement.dataset.theme =
      storedTheme === "lights_up" ? "lights-up" : "lights-down";
  }, theme);

  await page.route("**/api/auth/me", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        authenticated: true,
        multi_user_enabled: true,
        user: {
          id: "owner-1",
          display_name: "Alex",
          role: "owner",
          ui_theme: theme,
        },
        features: {
          llm_configured: true,
          live_channels_enabled: true,
        },
      }),
    });
  });

  await page.route("**/api/features", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        multi_user_enabled: true,
        live_channels_enabled: true,
        llm_configured: true,
        capabilities: { rooms: 1, session_object: 1 },
        user: {
          id: "owner-1",
          display_name: "Alex",
          role: "owner",
          ui_theme: theme,
        },
      }),
    });
  });

  await page.route("**/api/notifications**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], unread_count: 0 }),
    });
  });

  await page.route("**/api/messages**", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [] }),
    });
  });

  await page.route("**/api/rooms", async (route) => {
    if (route.request().method() !== "GET") {
      await route.continue();
      return;
    }
    state.pollCount += 1;
    if (opts.advanceOnPoll && state.pollCount > 1) {
      for (const room of state.rooms) {
        if (room.status === "playing" && room.now_playing) {
          room.now_playing.position_ms += 1000;
        }
      }
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ rooms: state.rooms }),
    });
  });

  await page.route("**/api/rooms/*/command", async (route) => {
    const url = new URL(route.request().url());
    const parts = url.pathname.split("/");
    const roomId = decodeURIComponent(parts[parts.length - 2] || "");
    const payload = (route.request().postDataJSON() || {}) as Record<string, unknown>;
    state.commands.push({ roomId, payload });
    const room = state.rooms.find((r) => r.id === roomId);
    if (!room) {
      await route.fulfill({
        status: 404,
        contentType: "application/json",
        body: JSON.stringify({
          ok: false,
          code: "room_not_found",
          detail: "That room is not in this household.",
        }),
      });
      return;
    }
    if (!room.now_playing || room.status === "idle") {
      await route.fulfill({
        status: 409,
        contentType: "application/json",
        body: JSON.stringify({
          ok: false,
          code: "room_idle",
          detail: "Nothing is playing in that room right now.",
        }),
      });
      return;
    }

    const cmd = String(payload.command || "").toLowerCase();
    const np = room.now_playing;

    if (cmd === "pause") {
      room.status = "paused";
    } else if (cmd === "play") {
      room.status = "playing";
    } else if (cmd === "toggle") {
      room.status = room.status === "playing" ? "paused" : "playing";
    } else if (cmd === "seek-10") {
      np.position_ms = Math.max(0, np.position_ms - 10_000);
    } else if (cmd === "seek+10") {
      np.position_ms = Math.min(np.duration_ms, np.position_ms + 10_000);
    } else if (cmd === "seek") {
      np.position_ms = Math.max(0, Number(payload.ms || 0));
    } else if (cmd === "subtitles") {
      np.subtitles_on = !np.subtitles_on;
    } else if (cmd === "volume_up") {
      np.volume = Math.min(100, np.volume + 10);
      np.muted = false;
    } else if (cmd === "volume_down") {
      np.volume = Math.max(0, np.volume - 10);
    } else if (cmd === "mute") {
      np.muted = !np.muted;
    } else if (cmd === "next") {
      if (np.media_type !== "episode") {
        await route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({
            ok: false,
            code: "no_next_item",
            detail: "Nothing else is queued next in this room.",
          }),
        });
        return;
      }
      np.rating_key = "ep-102";
      np.subtitle = "S01E02 · Late Call";
      np.position_ms = 0;
    }

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        ok: true,
        room_id: room.id,
        session_id: room.session_id,
        command: cmd,
        status: room.status,
        state: room.status,
        position_ms: np.position_ms,
        server_time_ms: Date.now(),
        subtitles_on: np.subtitles_on,
        volume: np.volume,
        muted: np.muted,
        now_playing: np,
      }),
    });
  });

  return state;
}

test.describe("Phone Remote (remote-phone)", () => {
  test("room picker, now-playing card, 1s position polling, D-pad, transport, chips, and idle state", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const state = await setupRemoteMocks(page, { advanceOnPoll: true });

    await page.goto("/remote");
    await expect(page.getByTestId("remote-phone-page")).toBeVisible();

    // Room picker defaults to first active room.
    await expect(page.getByTestId("remote-room-name")).toHaveText("Living Room TV");
    await expect(page.getByTestId("remote-status-pill")).toHaveText("Playing");

    // Now-playing card matches board structure.
    await expect(page.getByTestId("remote-now-playing-title")).toHaveText("Harbor Light");
    await expect(page.getByTestId("remote-now-playing-meta")).toHaveText("1951 · started by Alex");
    await expect(page.getByTestId("remote-time-elapsed")).toHaveText("38:12");
    await expect(page.getByTestId("remote-time-remaining")).toHaveText("-52:40");

    // 1-second polling updates position while open and visible.
    await expect(page.getByTestId("remote-time-elapsed")).not.toHaveText("38:12", {
      timeout: 3500,
    });
    expect(state.pollCount).toBeGreaterThanOrEqual(2);

    // Transport commands: pause -> play, seek-10, seek+10.
    await page.getByTestId("remote-play-pause").click();
    await expect(page.getByTestId("remote-status-pill")).toHaveText("Paused");

    await page.getByTestId("remote-seek-back").click();
    await page.getByTestId("remote-seek-forward").click();
    expect(state.commands.map((c) => c.payload.command)).toEqual([
      "pause",
      "seek-10",
      "seek+10",
    ]);

    // D-pad commands: up & ok.
    await page.getByTestId("remote-dpad-up").click();
    await page.getByTestId("remote-dpad-ok").click();
    await expect(page.getByTestId("remote-feedback")).toHaveText("Selected");

    // Subtitles chip toggles state.
    const subsChip = page.getByTestId("remote-chip-subtitles");
    await expect(subsChip).toHaveAttribute("aria-pressed", "false");
    await subsChip.click();
    await expect(subsChip).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("remote-feedback")).toHaveText("Subtitles on");

    // Volume chip expands inline volume controls (mute / up / down).
    await page.getByTestId("remote-chip-volume").click();
    await expect(page.getByTestId("remote-volume-panel")).toBeVisible();
    await page.getByTestId("remote-volume-up").click();
    await expect(page.getByTestId("remote-volume-value")).toHaveText("90%");
    await page.getByTestId("remote-volume-mute").click();
    await expect(page.getByTestId("remote-volume-value")).toHaveText("Muted");

    // Next on standalone movie surfaces structured error cleanly.
    await page.getByTestId("remote-chip-next").click();
    await expect(page.getByTestId("remote-feedback")).toContainText("Nothing else is queued next");

    // Switch to episode room (`Study TV`) and test `Next` advancing to S01E02.
    await page.getByTestId("remote-room-picker").click();
    await expect(page.getByTestId("remote-room-menu")).toBeVisible();
    await page.getByTestId("remote-room-option-room-study").click();
    await expect(page).toHaveURL(/\/rooms\/room-study\/remote$/);
    await expect(page.getByTestId("remote-now-playing-title")).toHaveText("Night Desk");
    await expect(page.getByTestId("remote-now-playing-meta")).toHaveText(
      "S01E01 · First Shift · started by Alex",
    );
    await page.getByTestId("remote-chip-next").click();
    await expect(page.getByTestId("remote-now-playing-meta")).toHaveText(
      "S01E02 · Late Call · started by Alex",
    );

    // Switch to idle room (`Den TV`) and verify clean idle state.
    await page.getByTestId("remote-room-picker").click();
    await page.getByTestId("remote-room-option-room-den").click();
    await expect(page.getByTestId("remote-status-pill")).toHaveText("Idle");
    await expect(page.getByTestId("remote-idle-state")).toBeVisible();
    await expect(page.getByTestId("remote-idle-state")).toContainText("Nothing playing in Den TV");
    await expect(page.getByTestId("remote-idle-explore")).toBeVisible();
    await expect(page.getByTestId("remote-idle-live")).toBeVisible();
  });

  test("empty state when no rooms are paired", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await setupRemoteMocks(page, { rooms: [] });

    await page.goto("/remote");
    await expect(page.getByTestId("remote-no-rooms")).toBeVisible();
    await expect(page.getByTestId("remote-no-rooms")).toContainText("No rooms paired yet");
    await expect(page.getByTestId("remote-manage-rooms")).toBeVisible();
  });

  test("390x844 phone has zero horizontal overflow and 1440x900 centers handheld card", async ({
    page,
  }) => {
    await setupRemoteMocks(page);

    // Phone viewport
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/remote");
    await expect(page.getByTestId("remote-card")).toBeVisible();
    const phoneOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(phoneOverflow).toBeLessThanOrEqual(0);

    // Desktop viewport (1440x900)
    await page.setViewportSize({ width: 1440, height: 900 });
    await expect(page.getByTestId("remote-card")).toBeVisible();
    const desktopMetrics = await page.evaluate(() => {
      const card = document.querySelector("[data-testid='remote-card']");
      const rect = card?.getBoundingClientRect();
      return {
        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
        cardWidth: rect?.width ?? 0,
        cardCenterOffset: rect
          ? Math.abs(rect.left + rect.width / 2 - window.innerWidth / 2)
          : 999,
      };
    });
    expect(desktopMetrics.overflow).toBeLessThanOrEqual(0);
    expect(desktopMetrics.cardWidth).toBeLessThanOrEqual(420);
    expect(desktopMetrics.cardCenterOffset).toBeLessThanOrEqual(24);
  });

  test("desktop keyboard arrows and Enter control the D-pad", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    const state = await setupRemoteMocks(page);

    await page.goto("/remote");
    // The card shows before the rooms load; keys only have a room to go to after.
    await expect(page.getByTestId("remote-now-playing")).toBeVisible();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("Enter");
    await expect
      .poll(() => state.commands.map((c) => c.payload.command))
      .toEqual(["right", "ok"]);
  });

  for (const theme of ["lights_down", "lights_up"] as const) {
    test(`WCAG 2 A/AA axe check passes in ${theme}`, async ({ page }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      await setupRemoteMocks(page, { theme });

      await page.goto("/remote");
      await expect(page.getByTestId("remote-now-playing")).toBeVisible();

      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa"])
        .analyze();
      expect(results.violations).toEqual([]);
    });
  }
});
