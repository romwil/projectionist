import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ROUTES } from "./backNav.ts";
import {
  initialLiveChannelsReady,
  liveChannelsReadyFromFeatures,
  LIVE_NAV_READY_KEY,
} from "./liveNavReady.ts";
import {
  PRIMARY_NAV_ITEMS,
  buildPrimaryBottomNavItems,
  buildPrimaryDrawerItems,
  buildPrimaryNavItems,
  buildShellNav,
  isPrimaryNavActive,
  primaryNavVisibleIds,
  shouldHidePrimaryBottomNav,
} from "./primaryNav.ts";

describe("primaryNav", () => {
  it("orders tabs Explore → Live → Library → Search, then Ask, the bell, and the account rows", () => {
    assert.deepEqual(
      PRIMARY_NAV_ITEMS.map((item) => item.id),
      ["explore", "live", "library", "search", "chat", "inbox", "settings", "admin"],
    );
    const owner = buildPrimaryNavItems({ role: "owner", isOwner: true });
    assert.deepEqual(
      owner.map((item) => item.id),
      ["explore", "library", "search", "chat", "inbox", "settings", "admin"],
    );
    const withLive = buildPrimaryNavItems({
      role: "owner",
      isOwner: true,
      liveChannelsReady: true,
    });
    assert.deepEqual(
      withLive.map((item) => item.id),
      ["explore", "live", "library", "search", "chat", "inbox", "settings", "admin"],
    );
  });

  it("sorts the peers into the shell's slots", () => {
    const shell = buildShellNav({ role: "owner", isOwner: true, liveChannelsReady: true });
    assert.deepEqual(
      shell.tabs.map((item) => item.id),
      ["explore", "live", "library", "search"],
    );
    assert.deepEqual(
      shell.tabs.map((item) => item.label),
      ["Explore", "Live", "Library", "Search"],
    );
    assert.equal(shell.action?.id, "chat");
    assert.equal(shell.action?.label, "Ask the curator");
    assert.equal(shell.action?.shortLabel, "Ask");
    assert.equal(shell.action?.icon, "auto_awesome");
    assert.equal(shell.action?.testId, "topbar-ask-link");
    assert.equal(shell.inbox?.testId, "topbar-inbox-button");
    assert.deepEqual(
      shell.account.map((item) => [item.id, item.testId]),
      [
        ["settings", "account-menu-settings"],
        ["admin", "account-menu-admin"],
      ],
    );
    assert.equal(shell.tabs.find((item) => item.id === "library")?.testId, "topbar-library-link");
  });

  it("hides Live from the tabs when there are no channels", () => {
    const shell = buildShellNav({ role: "member", liveChannelsReady: false });
    assert.equal(shell.tabs.some((item) => item.id === "live"), false);
  });

  it("hides Admin for members (BD-2: no My Journey peer)", () => {
    const ids = primaryNavVisibleIds({ role: "member", isOwner: false });
    assert.deepEqual(ids, ["explore", "library", "search", "chat", "inbox", "settings"]);
    assert.equal(ids.includes("my-journey"), false);
  });

  it("paints public peers while auth is unresolved and never includes Admin", () => {
    const unresolved = primaryNavVisibleIds({
      role: "owner",
      isOwner: true,
      multiUserEnabled: true,
      authReady: false,
    });
    assert.deepEqual(unresolved, ["explore", "library", "search", "chat", "inbox", "settings"]);
    assert.equal(unresolved.includes("admin"), false);
    assert.equal(unresolved.includes("live"), false);

    const unresolvedWithLive = primaryNavVisibleIds({
      role: "owner",
      isOwner: true,
      authReady: false,
      liveChannelsReady: true,
    });
    assert.deepEqual(unresolvedWithLive, ["explore", "live", "library", "search", "chat", "inbox", "settings"]);
    assert.equal(unresolvedWithLive.includes("admin"), false);

    const memberAfterReady = primaryNavVisibleIds({
      role: "member",
      isOwner: false,
      multiUserEnabled: true,
      authReady: true,
    });
    assert.equal(memberAfterReady.includes("admin"), false);
    assert.deepEqual(memberAfterReady, ["explore", "library", "search", "chat", "inbox", "settings"]);

    const itemsUnresolved = buildPrimaryNavItems({
      role: "owner",
      isOwner: true,
      authReady: false,
    });
    assert.equal(itemsUnresolved.some((item) => item.id === "admin"), false);
  });

  it("shows Live for owner, member, and youth when ready without a Tunarr URL", () => {
    const features = {
      features: {
        live_channels_enabled: true,
        live_channels_ready: true,
      },
    };
    assert.equal(features.tunarr, undefined);
    assert.equal(liveChannelsReadyFromFeatures(features), true);
    const ready = liveChannelsReadyFromFeatures(features);
    const cases = [
      { role: "owner", isOwner: true, liveChannelsReady: ready },
      { role: "member", isOwner: false, liveChannelsReady: ready },
      { role: "member", isOwner: false, isYouth: true, liveChannelsReady: ready },
    ];
    for (const opts of cases) {
      const items = buildPrimaryNavItems(opts);
      assert.equal(items.some((item) => item.id === "live" && item.to === ROUTES.live), true);
      assert.equal(items.some((item) => item.id === "admin"), Boolean(opts.isOwner));
      const drawer = buildPrimaryDrawerItems(opts);
      assert.equal(drawer.some((item) => item.id === "live"), true);
    }
    const youth = buildPrimaryNavItems(cases[2]);
    assert.equal(youth.find((item) => item.id === "chat")?.label, "Ask");
    assert.equal(youth.find((item) => item.id === "explore")?.label, "Browse");
    assert.equal(youth.some((item) => item.id === "admin"), false);
  });

  it("youth sees Ask/Browse labels, never Admin or My Journey", () => {
    const items = buildPrimaryNavItems({
      role: "member",
      isOwner: false,
      isYouth: true,
    });
    assert.equal(items.find((i) => i.id === "chat")?.label, "Ask");
    assert.equal(items.find((i) => i.id === "explore")?.label, "Browse");
    assert.equal(items.some((i) => i.id === "admin"), false);
    assert.equal(items.some((i) => i.id === "my-journey"), false);
  });

  it("legacy guest role sees the same peers as a member", () => {
    assert.deepEqual(
      primaryNavVisibleIds({ role: "guest" }),
      primaryNavVisibleIds({ role: "member" }),
    );
  });

  it("shapes the same peers for the drawer with app-nav test ids", () => {
    const owner = buildPrimaryDrawerItems({ role: "owner", isOwner: true });
    assert.deepEqual(
      owner.map((item) => item.id),
      buildPrimaryNavItems({ role: "owner", isOwner: true }).map((item) => item.id),
    );
    assert.deepEqual(
      owner.map((item) => item.testId),
      [
        "app-nav-explore",
        "app-nav-library",
        "app-nav-search",
        "app-nav-chat",
        "app-nav-inbox",
        "app-nav-settings",
        "app-nav-admin",
      ],
    );
    assert.ok(owner.every((item) => item.kind === "primary" && item.label && item.to));
    const beforeAuth = buildPrimaryDrawerItems({ isOwner: true, authReady: false });
    assert.deepEqual(beforeAuth.map((item) => item.id), ["explore", "library", "search", "chat", "inbox", "settings"]);
    assert.equal(beforeAuth.some((item) => item.id === "admin"), false);
  });

  it("keeps Live in the pending-auth peer set when this install already knows it", () => {
    const storage = new Map();
    const memory = {
      getItem: (key) => (storage.has(key) ? storage.get(key) : null),
      setItem: (key, value) => storage.set(key, String(value)),
      removeItem: (key) => storage.delete(key),
    };
    globalThis.window = { __PROJECTIONIST_NAV__: { liveChannelsReady: true } };
    try {
      assert.equal(initialLiveChannelsReady(memory), true);
      assert.equal(memory.getItem(LIVE_NAV_READY_KEY), "1");
      const ids = primaryNavVisibleIds({
        role: "owner",
        isOwner: true,
        multiUserEnabled: true,
        authReady: false,
        liveChannelsReady: initialLiveChannelsReady(memory),
      });
      assert.deepEqual(ids, ["explore", "live", "library", "search", "chat", "inbox", "settings"]);
      assert.equal(ids.includes("admin"), false);
    } finally {
      delete globalThis.window;
    }
  });

  it("marks chat active for /chat", () => {
    assert.equal(
      isPrimaryNavActive({ id: "chat", to: ROUTES.chat }, ROUTES.chat),
      true,
    );
    assert.equal(
      isPrimaryNavActive({ id: "search", to: ROUTES.search }, ROUTES.search),
      true,
    );
  });

  it("marks Library active on the hub and its sub-pages", () => {
    const library = { id: "library", to: ROUTES.library };
    assert.equal(isPrimaryNavActive(library, "/library"), true);
    assert.equal(isPrimaryNavActive(library, "/library/saved"), true);
    assert.equal(isPrimaryNavActive(library, "/librarything"), false);
  });
});

describe("buildPrimaryBottomNavItems (app shell)", () => {
  it("is the top bar's tabs plus Ask, from the same model", () => {
    const items = buildPrimaryBottomNavItems({ role: "member", isOwner: false });
    assert.deepEqual(items.map((item) => item.id), ["explore", "library", "search", "chat"]);
    assert.equal(items.at(-1).shortLabel, "Ask");
  });

  it("fits Live as the fifth tab, with Settings and Admin in the account menu", () => {
    for (const opts of [
      { role: "owner", isOwner: true, liveChannelsReady: true },
      { role: "member", isOwner: false, liveChannelsReady: true },
      { role: "member", isOwner: false, isYouth: true, liveChannelsReady: true },
    ]) {
      const items = buildPrimaryBottomNavItems(opts);
      assert.deepEqual(
        items.map((item) => item.id),
        ["explore", "live", "library", "search", "chat"],
        opts.role,
      );
      assert.equal(items.some((item) => item.placement === "account"), false, opts.role);
    }
  });

  it("uses the youth labels Browse and Ask", () => {
    const items = buildPrimaryBottomNavItems({ role: "member", isYouth: true });
    assert.equal(items.find((item) => item.id === "explore")?.label, "Browse");
    assert.equal(items.find((item) => item.id === "chat")?.shortLabel, "Ask");
  });
});

describe("shouldHidePrimaryBottomNav (UX-014)", () => {
  it("hides over the player routes", () => {
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/watch/123" }), true);
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/watch/123/popout" }), true);
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/live/watch" }), true);
  });

  it("never paints on the sign-in, join, or setup doors (UX-011)", () => {
    for (const pathname of ["/login", "/login/", "/join", "/setup"]) {
      assert.equal(shouldHidePrimaryBottomNav({ pathname }), true, pathname);
    }
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/loginx" }), false);
  });

  it("stays visible on ordinary routes", () => {
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/explore" }), false);
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/live" }), false);
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/admin/home" }), true);
    assert.equal(shouldHidePrimaryBottomNav({ pathname: "/admin" }), true);
  });

  it("hides only when the composer is focused on iOS, not elsewhere", () => {
    assert.equal(
      shouldHidePrimaryBottomNav({ pathname: "/chat", composerFocused: true, isIos: true }),
      true,
    );
    assert.equal(
      shouldHidePrimaryBottomNav({ pathname: "/chat", composerFocused: true, isIos: false }),
      false,
    );
    assert.equal(
      shouldHidePrimaryBottomNav({ pathname: "/chat", composerFocused: false, isIos: true }),
      false,
    );
  });
});
