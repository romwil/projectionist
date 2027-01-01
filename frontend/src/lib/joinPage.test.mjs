import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, it } from "node:test";
import {
  formatInviteExpiry,
  isLocalOnlyJoin,
  joinCuratorWelcome,
  joinLede,
  joinSeatHeading,
  joinYouthApproval,
  joinMethods,
  joinStepLabel,
  openInAppUrl,
  resolveInitialCuratorId,
} from "./joinPage.ts";

const src = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("join page copy and onboarding helpers (GRO-009 / 11h)", () => {
  it("never mentions Plex on a local-only install", () => {
    const methods = joinMethods(["local"], ["plex", "local"]);
    assert.deepEqual(methods, { plex: false, oidc: false, local: true });
    assert.equal(isLocalOnlyJoin(methods), true);
    for (const loading of [true, false]) {
      for (const hasInvite of [true, false]) {
        assert.doesNotMatch(joinLede({ loading, hasInvite, methods }), /plex/i);
      }
    }
    assert.equal(
      joinLede({ loading: false, hasInvite: true, methods }),
      "Choose a username and password to join.",
    );
  });

  it("an invite that only allows local is local-only even when Plex is on", () => {
    const methods = joinMethods(["plex", "local"], ["local"]);
    assert.equal(isLocalOnlyJoin(methods), true);
    assert.doesNotMatch(joinLede({ loading: false, hasInvite: true, methods }), /plex/i);
  });

  it("keeps the Plex sentence when Plex is how this invite signs in", () => {
    const methods = joinMethods(["plex", "local"], ["plex", "local"]);
    assert.equal(isLocalOnlyJoin(methods), false);
    assert.match(joinLede({ loading: false, hasInvite: true, methods }), /Sign in with Plex/);
  });

  it("an owner-picked Plex user does not ask for a Plex password", () => {
    const methods = joinMethods(["local", "oidc"], ["local", "oidc"]);
    const lede = joinLede({ loading: false, hasInvite: true, methods, plexMatched: true });
    assert.equal(lede, "Pick how you’ll sign in. No Plex password needed.");
    assert.doesNotMatch(lede, /passkey/i);
  });

  it("a Plex-only matched invite still names Plex as the way in", () => {
    const methods = joinMethods(["plex"], ["plex"]);
    const lede = joinLede({ loading: false, hasInvite: true, methods, plexMatched: true });
    assert.equal(lede, "Sign in with Plex to join.");
  });

  it("SSO without Plex does not mention Plex", () => {
    const methods = joinMethods(["oidc", "local"], ["oidc", "local"]);
    assert.doesNotMatch(joinLede({ loading: false, hasInvite: true, methods }), /plex/i);
  });

  it("open-in-app carries the server and the invite token, not a credential", () => {
    const href = openInAppUrl("https://house.example:8788", "invite.raw.mac");
    const url = new URL(href);
    assert.equal(url.protocol, "projectionist:");
    assert.equal(url.hostname, "join");
    assert.equal(url.searchParams.get("base"), "https://house.example:8788");
    assert.equal(url.searchParams.get("token"), "invite.raw.mac");
    assert.equal(url.searchParams.has("credential"), false);
  });

  it("resolves initial curator cleanly for adult and youth invites", () => {
    const curators = [
      { id: "classic-curator", youth_friendly: true },
      { id: "blunt-archivist", youth_friendly: false },
      { id: "enthusiastic-scout", youth_friendly: true },
    ];
    assert.equal(
      resolveInitialCuratorId({
        invite: { is_youth: false, curator_id: null, curator: null },
        curators,
        defaultCuratorId: "classic-curator",
        defaultYouthCuratorId: "enthusiastic-scout",
      }),
      "classic-curator",
    );
    assert.equal(
      resolveInitialCuratorId({
        invite: { is_youth: false, curator_id: "blunt-archivist", curator: null },
        curators,
        defaultCuratorId: "classic-curator",
        defaultYouthCuratorId: "enthusiastic-scout",
      }),
      "blunt-archivist",
    );
    assert.equal(
      resolveInitialCuratorId({
        invite: { is_youth: true, curator_id: "enthusiastic-scout", curator: null },
        curators,
        defaultCuratorId: "classic-curator",
        defaultYouthCuratorId: "enthusiastic-scout",
      }),
      "enthusiastic-scout",
    );
    assert.equal(
      resolveInitialCuratorId({
        invite: { is_youth: true, curator_id: null, curator: null },
        curators,
        defaultCuratorId: "classic-curator",
        defaultYouthCuratorId: "enthusiastic-scout",
      }),
      "enthusiastic-scout",
    );
  });

  it("formats expiry dates safely and labels steps", () => {
    assert.equal(formatInviteExpiry(null), "");
    assert.equal(formatInviteExpiry(0), "");
    assert.match(formatInviteExpiry(1796428800), /[A-Z][a-z]{2}\s+\d{1,2}/);
    assert.equal(joinStepLabel(1, false), "Pick your curator");
    assert.equal(joinStepLabel(1, true), "Your account");
    assert.equal(joinStepLabel(2, false), "Sign in");
    assert.equal(joinStepLabel(3, false), "Ready");
  });

  it("names the inviter and curator without library data", () => {
    assert.equal(joinSeatHeading("Jordan"), "Jordan saved you a seat.");
    assert.equal(joinSeatHeading("  "), "Someone saved you a seat.");
    assert.equal(joinYouthApproval("Jordan"), "Jordan approves it first.");
    assert.equal(joinCuratorWelcome("Arthur"), "Arthur will be here when you sit down.");
    assert.equal(joinCuratorWelcome(""), "");
  });

  it("JoinPage renders Plex words only behind plexEnabled or an active Plex wait", () => {
    const source = readFileSync(join(src, "pages", "JoinPage.tsx"), "utf8");
    const view = source.slice(source.indexOf('  return (\n    <div className="au"'));
    assert.match(source, /joinLede\(/);
    assert.match(view, /showLocal \|\| localOnly \?/);
    const jsxPlex = [...view.matchAll(/>[^<>{}]*Plex[^<>{}]*</g)].map((m) => ({
      text: m[0],
      at: m.index,
    }));
    for (const { text, at } of jsxPlex) {
      const before = view.slice(0, at);
      const guard = Math.max(
        before.lastIndexOf("{plexEnabled ? ("),
        before.lastIndexOf("{waitingForPlex ? ("),
        before.lastIndexOf("{invite?.plex_matched ? ("),
      );
      const closed = before.lastIndexOf(") : null}");
      assert.ok(guard > closed, `unguarded Plex copy: ${text}`);
    }
  });
});
