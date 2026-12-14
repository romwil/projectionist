import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  accountRoleLabel,
  avatarInitial,
  buildAccountMenu,
  nextMenuIndex,
} from "./accountMenu.ts";

const ids = (rows) => rows.map((row) => row.id);

describe("account menu (app shell)", () => {
  it("gives an owner Profile & settings, then Admin, then Help, Privacy, About", () => {
    const menu = buildAccountMenu({ role: "owner", isOwner: true, multiUserEnabled: true });
    assert.deepEqual(ids(menu.links), ["settings", "admin"]);
    assert.deepEqual(
      menu.links.map((row) => row.testId),
      ["account-menu-settings", "account-menu-admin"],
    );
    assert.equal(menu.links[0].label, "Profile & settings");
    assert.deepEqual(ids(menu.footer), ["help", "privacy", "about"]);
    assert.equal(menu.footer.at(-1).label, "About Projectionist");
    assert.equal(menu.showSignOut, true);
  });

  it("never shows Admin to a member, a guest or youth", () => {
    for (const opts of [
      { role: "member", multiUserEnabled: true },
      { role: "guest", multiUserEnabled: true },
      { role: "member", isYouth: true, multiUserEnabled: true },
      { role: "owner", isOwner: true, isYouth: true, multiUserEnabled: true },
    ]) {
      assert.deepEqual(ids(buildAccountMenu(opts).links), ["settings"], JSON.stringify(opts));
    }
  });

  it("waits for auth before showing Admin", () => {
    const menu = buildAccountMenu({ role: "owner", isOwner: true, authReady: false });
    assert.deepEqual(ids(menu.links), ["settings"]);
  });

  it("shows youth Help only", () => {
    const menu = buildAccountMenu({ role: "member", isYouth: true, multiUserEnabled: true });
    assert.deepEqual(ids(menu.footer), ["help"]);
  });

  it("hides Sign out in single-owner mode with no login", () => {
    const menu = buildAccountMenu({ role: "owner", isOwner: true, multiUserEnabled: false });
    assert.equal(menu.showSignOut, false);
    assert.deepEqual(ids(menu.links), ["settings", "admin"]);
  });

  it("labels roles Owner, Member and Guest", () => {
    assert.equal(accountRoleLabel("owner"), "Owner");
    assert.equal(accountRoleLabel("MEMBER"), "Member");
    assert.equal(accountRoleLabel("guest"), "Guest");
    assert.equal(accountRoleLabel(""), "Member");
  });

  it("uses one capital letter for the avatar", () => {
    assert.equal(avatarInitial("will"), "W");
    assert.equal(avatarInitial("  Ana María "), "A");
    assert.equal(avatarInitial(""), "?");
  });

  it("moves through rows with arrows, wrapping, and jumps with Home and End", () => {
    assert.equal(nextMenuIndex(5, -1, "ArrowDown"), 0);
    assert.equal(nextMenuIndex(5, -1, "ArrowUp"), 4);
    assert.equal(nextMenuIndex(5, 4, "ArrowDown"), 0);
    assert.equal(nextMenuIndex(5, 0, "ArrowUp"), 4);
    assert.equal(nextMenuIndex(5, 2, "Home"), 0);
    assert.equal(nextMenuIndex(5, 2, "End"), 4);
    assert.equal(nextMenuIndex(5, 2, "a"), 2);
    assert.equal(nextMenuIndex(0, 0, "ArrowDown"), -1);
  });
});
