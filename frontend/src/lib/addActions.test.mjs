import assert from "node:assert/strict";
import test from "node:test";

import {
  collectAddableFromMessage,
  groupAddableItems,
  isAddableToRadarr,
  itemIsAcquirable,
  lastAssistantHasTitleCards,
  normalizePendingTokens,
  normalizeUserRole,
  resolveAddCapability,
  ASK_OWNER_COPY,
  summarizePendingTokenActions,
  tokenConfirmButtonLabel,
  tokenConfirmFailureMessage,
  tokenConfirmPrompt,
  tokenConfirmSuccessMessage,
} from "./addActions.ts";

test("lastAssistantHasTitleCards detects in-chat bulk confirm host", () => {
  assert.equal(lastAssistantHasTitleCards([]), false);
  assert.equal(
    lastAssistantHasTitleCards([
      { role: "user", blocks: [{ type: "text", content: "hi" }] },
      { role: "assistant", blocks: [{ type: "text", content: "hello" }] },
    ]),
    false,
  );
  assert.equal(
    lastAssistantHasTitleCards([
      {
        role: "assistant",
        blocks: [
          { type: "text", content: "picks" },
          { type: "title_cards", items: [{ title: "Dumbo" }] },
        ],
      },
    ]),
    true,
  );
});

test("normalizePendingTokens accepts legacy string tokens", () => {
  assert.deepEqual(normalizePendingTokens(["abc", "def"]), [
    { token: "abc", action: "add_radarr" },
    { token: "def", action: "add_radarr" },
  ]);
});

test("normalizePendingTokens preserves action metadata", () => {
  assert.deepEqual(
    normalizePendingTokens([
      { token: "a", action: "remove_arr" },
      { token: "b", action: "remove_arr" },
    ]),
    [
      { token: "a", action: "remove_arr" },
      { token: "b", action: "remove_arr" },
    ],
  );
});

test("token confirm copy distinguishes removals from adds", () => {
  const removals = [
    { token: "a", action: "remove_arr" },
    { token: "b", action: "remove_arr" },
  ];
  assert.equal(tokenConfirmPrompt(2, removals), "Confirm all 2 proposed removals?");
  assert.equal(tokenConfirmButtonLabel(2, removals), "Confirm all 2 removals");
  assert.equal(tokenConfirmSuccessMessage(2, removals), "Confirmed 2 removals.");
  assert.equal(tokenConfirmFailureMessage(removals), "Could not confirm proposed removals.");

  const adds = [
    { token: "a", action: "add_radarr" },
    { token: "b", action: "add_sonarr" },
  ];
  assert.equal(tokenConfirmPrompt(2, adds), "Confirm all 2 proposed adds?");
  assert.equal(tokenConfirmButtonLabel(2, adds), "Confirm all 2 adds");
});

test("summarizePendingTokenActions counts mixed action types", () => {
  assert.deepEqual(
    summarizePendingTokenActions([
      { token: "a", action: "remove_arr" },
      { token: "b", action: "add_radarr" },
      { token: "c", action: "create_plex_collection" },
    ]),
    { add: 1, remove: 1, plex: 1, other: 0 },
  );
});

test("token confirm copy uses generic actions for mixed tokens", () => {
  const mixed = [
    { token: "a", action: "remove_arr" },
    { token: "b", action: "add_radarr" },
  ];
  assert.equal(tokenConfirmPrompt(2, mixed), "Confirm all 2 proposed actions?");
  assert.equal(tokenConfirmButtonLabel(2, mixed), "Confirm all 2");
  assert.equal(tokenConfirmSuccessMessage(2, mixed), "Confirmed 2 actions.");
  assert.equal(tokenConfirmFailureMessage(mixed), "Could not confirm proposed actions.");
});

test("token confirm copy for single removal and plex-only batches", () => {
  const oneRemoval = [{ token: "a", action: "remove_arr" }];
  assert.equal(tokenConfirmPrompt(1, oneRemoval), "Confirm this proposed removal?");
  assert.equal(tokenConfirmButtonLabel(1, oneRemoval), "Confirm removal");
  assert.equal(tokenConfirmSuccessMessage(1, oneRemoval), "Confirmed 1 removal.");

  const onePlex = [{ token: "a", action: "create_plex_collection" }];
  assert.equal(tokenConfirmPrompt(1, onePlex), "Confirm this proposed Plex action?");
  assert.equal(tokenConfirmButtonLabel(1, onePlex), "Confirm Plex action");

  const plexOnly = [
    { token: "a", action: "create_plex_collection" },
    { token: "b", action: "add_to_plex_collection" },
  ];
  assert.equal(tokenConfirmPrompt(2, plexOnly), "Confirm all 2 proposed Plex actions?");
  assert.equal(tokenConfirmButtonLabel(2, plexOnly), "Confirm all 2 Plex actions");
});

test("normalizePendingTokens drops empty entries", () => {
  assert.deepEqual(normalizePendingTokens([null, {}, { token: "ok", action: "remove_arr" }]), [
    { token: "ok", action: "remove_arr" },
  ]);
});

test("collectAddableFromMessage counts only Sonarr-addable shows (needs tvdb_id)", () => {
  const message = {
    role: "assistant",
    blocks: [
      {
        type: "title_cards",
        items: [
          { title: "Back in Time for the Weekend", media_type: "show", tmdb_id: 1, tvdb_id: 10, year: 2016 },
          { title: "Back in Time for the Corner Shop", media_type: "show", tmdb_id: 2, tvdb_id: 20, year: 2020 },
          {
            title: "Back in Time for the Corner Shop",
            media_type: "show",
            tmdb_id: 3,
            year: 2023,
            add_blocked_reason: "Can't add — no TVDB id yet",
          },
        ],
      },
    ],
  };
  const { sonarr } = collectAddableFromMessage(message, { requestPath: "arr", role: "owner" });
  assert.equal(sonarr.length, 2);
  assert.deepEqual(
    sonarr.map((item) => item.year),
    [2016, 2020],
  );
});

test("collectAddableFromMessage ignores empty placeholder cards", () => {
  const message = {
    role: "assistant",
    blocks: [
      {
        type: "title_cards",
        items: [
          { title: "Ready", media_type: "show", tvdb_id: 1 },
          { media_type: "show" },
          { title: "No TVDB", media_type: "show", tmdb_id: 2 },
        ],
      },
    ],
  };
  const { sonarr } = collectAddableFromMessage(message, { requestPath: "arr" });
  assert.equal(sonarr.length, 1);
  assert.equal(sonarr[0].title, "Ready");
});

test("normalizeUserRole treats single-user as owner and maps guest to member", () => {
  assert.equal(normalizeUserRole("guest", { multiUserEnabled: false }), "owner");
  assert.equal(normalizeUserRole("member"), "member");
  assert.equal(normalizeUserRole("guest"), "member");
});

test("resolveAddCapability maps legacy guest to member capability", () => {
  const guest = resolveAddCapability({ role: "guest", requestPath: "seerr" });
  assert.equal(guest.role, "member");
  assert.equal(guest.canAdd, false);
  assert.equal(guest.canRequest, true);
  assert.equal(guest.showGuidedCopy, false);

  const memberSeerr = resolveAddCapability({ role: "member", requestPath: "seerr" });
  assert.equal(memberSeerr.canAdd, false);
  assert.equal(memberSeerr.canRequest, true);
  assert.equal(memberSeerr.showGuidedCopy, false);

  const ownerArr = resolveAddCapability({ role: "owner", requestPath: "arr" });
  assert.equal(ownerArr.canAdd, true);
  assert.equal(ownerArr.canRequest, false);
});

test("only the owner adds to Radarr/Sonarr; members see Ask the owner (SEC-006)", () => {
  const memberArr = resolveAddCapability({ role: "member", requestPath: "arr" });
  assert.equal(memberArr.canAdd, false);
  assert.equal(memberArr.canRequest, false);
  assert.equal(memberArr.showGuidedCopy, true);
  assert.equal(memberArr.guidedCopy, ASK_OWNER_COPY);

  const singleUser = resolveAddCapability({ role: "member", requestPath: "arr", multiUserEnabled: false });
  assert.equal(singleUser.canAdd, true);
});

test("youth never add to Radarr or Sonarr; they may request on the Seerr path", () => {
  const youthArr = resolveAddCapability({ role: "member", requestPath: "arr", isYouth: true });
  assert.equal(youthArr.canAdd, false);
  assert.equal(youthArr.canRequest, false);
  assert.equal(youthArr.showGuidedCopy, false);
  const youthSeerrCap = resolveAddCapability({ role: "member", requestPath: "seerr", isYouth: true });
  assert.equal(youthSeerrCap.canAdd, false);
  assert.equal(youthSeerrCap.canRequest, true);
  const items = [{ title: "Dune", media_type: "movie", tmdb_id: 1 }];
  const youthSeerr = groupAddableItems(items, { requestPath: "seerr", role: "member", isYouth: true });
  assert.deepEqual(youthSeerr, { radarr: [], sonarr: [], seerr: items });
});

test("groupAddableItems treats legacy guest as member", () => {
  const items = [
    { title: "Dune", media_type: "movie", tmdb_id: 1 },
    { title: "Severance", media_type: "show", tvdb_id: 2, tmdb_id: 3 },
  ];
  const guest = groupAddableItems(items, { requestPath: "arr", role: "guest" });
  const memberArr = groupAddableItems(items, { requestPath: "arr", role: "member" });
  assert.deepEqual(guest, memberArr);
  assert.deepEqual(memberArr, { radarr: [], sonarr: [], seerr: [] });
  const member = groupAddableItems(items, { requestPath: "seerr", role: "member" });
  assert.equal(member.seerr.length, 2);
  assert.equal(member.radarr.length, 0);
});

test("isAddableToRadarr hides owned, queued, and Plex-backed titles", () => {
  const gap = { title: "Gap", media_type: "movie", tmdb_id: 4 };
  assert.equal(isAddableToRadarr(gap), true);
  assert.equal(itemIsAcquirable(gap), true);
  assert.equal(isAddableToRadarr({ ...gap, in_library: true }), false);
  assert.equal(isAddableToRadarr({ ...gap, rating_key: "101" }), false);
  assert.equal(isAddableToRadarr({ ...gap, in_radarr: true }), false);
  assert.equal(isAddableToRadarr({ ...gap, already_queued: true }), false);
});

test("groupAddableItems skips owned and queued movies", () => {
  const items = [
    { title: "Owned flag", media_type: "movie", tmdb_id: 1, in_library: true },
    { title: "Owned plex", media_type: "movie", tmdb_id: 2, rating_key: "99" },
    { title: "Queued", media_type: "movie", tmdb_id: 3, in_radarr: true },
    { title: "Gap", media_type: "movie", tmdb_id: 4 },
  ];
  const owner = groupAddableItems(items, { requestPath: "arr", role: "owner" });
  assert.equal(owner.radarr.length, 1);
  assert.equal(owner.radarr[0].title, "Gap");
});

test("an autoconfirm member gets the add button; Youth and the Seerr path do not (BD-3)", () => {
  const on = resolveAddCapability({ role: "member", requestPath: "arr", autoconfirmAdds: true });
  assert.equal(on.canAdd, true);
  assert.equal(on.showGuidedCopy, false);
  const off = resolveAddCapability({ role: "member", requestPath: "arr" });
  assert.equal(off.canAdd, false);
  assert.equal(off.guidedCopy, ASK_OWNER_COPY);
  const youth = resolveAddCapability({
    role: "member",
    requestPath: "arr",
    isYouth: true,
    autoconfirmAdds: true,
  });
  assert.equal(youth.canAdd, false);
  const seerr = resolveAddCapability({ role: "member", requestPath: "seerr", autoconfirmAdds: true });
  assert.equal(seerr.canAdd, false);
  const items = [{ title: "Gap", media_type: "movie", tmdb_id: 4 }];
  const grouped = groupAddableItems(items, { requestPath: "arr", role: "member", autoconfirmAdds: true });
  assert.equal(grouped.radarr.length, 1);
});
