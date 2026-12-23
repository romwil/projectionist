import assert from "node:assert/strict";
import test from "node:test";
import { formatLastSignIn, memberRoleLine, memberStatus } from "./adminMembers.ts";

test("role line names owner, member and youth with the household rating", () => {
  assert.equal(memberRoleLine({ role: "owner" }), "Owner");
  assert.equal(memberRoleLine({ role: "member" }), "Member");
  assert.equal(memberRoleLine({ role: "member", is_youth: true }, "PG"), "Youth · up to PG");
});

test("status pill: disabled beats youth beats active", () => {
  assert.deepEqual(memberStatus({ disabled: true, is_youth: true }), { label: "Disabled", tone: "err" });
  assert.deepEqual(memberStatus({ is_youth: true }), { label: "Youth-safe", tone: "mut" });
  assert.deepEqual(memberStatus({}), { label: "Active", tone: "ok" });
});

test("last sign-in reads like the board", () => {
  const now = new Date(2026, 11, 4, 15, 0, 0);
  const at = (d) => d.getTime() / 1000;
  assert.equal(formatLastSignIn(null, now), "—");
  assert.equal(formatLastSignIn(at(new Date(2026, 11, 4, 14, 58)), now), "Now");
  assert.equal(formatLastSignIn(at(new Date(2026, 11, 4, 13, 0)), now), "2 h ago");
  assert.equal(formatLastSignIn(at(new Date(2026, 11, 3, 21, 0)), now), "Yesterday");
});
