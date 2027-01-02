import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  AUTH_METHOD_ORDER,
  LOGIN_PRODUCT_STATEMENT,
  hasDeviceCodeSignIn,
  hostAllowsPasskey,
  loginDoorDecision,
  loginLede,
  parseInviteInput,
  resolveAuthMethods,
  resolveSignInMethods,
  shouldExpandLocalForm,
  signInSubtitle,
  visibleSignInMethods,
} from "./loginScreen.ts";

describe("resolveAuthMethods", () => {
  it("puts Plex first even when local is listed first upstream", () => {
    assert.deepEqual(resolveAuthMethods(["local", "oidc", "plex"]), ["plex", "oidc", "local"]);
  });

  it("drops unknown and empty methods", () => {
    assert.deepEqual(resolveAuthMethods(["plex", "", "password", "LOCAL"]), ["plex", "local"]);
  });

  it("returns an empty list when nothing is enabled", () => {
    assert.deepEqual(resolveAuthMethods(null), []);
    assert.deepEqual(resolveAuthMethods([]), []);
  });

  it("keeps the canonical order constant", () => {
    assert.deepEqual(AUTH_METHOD_ORDER, ["plex", "oidc", "local"]);
  });
});

describe("resolveSignInMethods", () => {
  it("puts passkey ahead of plex, oidc, and local when advertised", () => {
    assert.deepEqual(resolveSignInMethods(["local", "plex", "passkey", "oidc"]), [
      "passkey",
      "plex",
      "oidc",
      "local",
    ]);
  });

  it("omits passkey when the server does not advertise it", () => {
    assert.deepEqual(resolveSignInMethods(["local", "plex"]), ["plex", "local"]);
  });
});

describe("visibleSignInMethods", () => {
  it("keeps passkey on a named host", () => {
    assert.equal(hostAllowsPasskey("projectionist.example"), true);
    assert.deepEqual(visibleSignInMethods(["passkey", "plex"], "localhost"), ["passkey", "plex"]);
  });

  it("hides passkey on an IP address so the next method is primary", () => {
    assert.equal(hostAllowsPasskey("127.0.0.1"), false);
    assert.equal(hostAllowsPasskey("::1"), false);
    assert.deepEqual(visibleSignInMethods(["passkey", "plex", "local"], "127.0.0.1"), [
      "plex",
      "local",
    ]);
  });
});

describe("signInSubtitle", () => {
  it("uses passkey-first copy when passkeys are enabled", () => {
    assert.match(signInSubtitle(["passkey", "plex"]), /passkey is the quickest/i);
  });

  it("mentions Plex when Plex is enabled without passkey", () => {
    const sub = signInSubtitle(["plex", "local"]);
    assert.match(sub, /Welcome back/i);
    assert.match(sub, /Plex/i);
    assert.doesNotMatch(sub, /multi-user/i);
  });

  it("stays generic when neither passkey nor Plex is enabled", () => {
    const sub = signInSubtitle(["local"]);
    assert.match(sub, /Welcome back/i);
    assert.doesNotMatch(sub, /Plex/i);
  });
});

describe("hasDeviceCodeSignIn", () => {
  it("returns false when no device-code capability is advertised", () => {
    assert.equal(hasDeviceCodeSignIn(null), false);
    assert.equal(hasDeviceCodeSignIn({ auth_methods: ["plex"], capabilities: {} }), false);
  });

  it("detects device_code capability or sign_in flag", () => {
    assert.equal(hasDeviceCodeSignIn({ capabilities: { device_code: 1 } }), true);
    assert.equal(hasDeviceCodeSignIn({ sign_in: { device_code_enabled: true } }), true);
    assert.equal(hasDeviceCodeSignIn({ auth_methods: ["plex", "device_code"] }), true);
  });
});

describe("shouldExpandLocalForm", () => {
  it("expands immediately only for local-only households", () => {
    assert.equal(shouldExpandLocalForm(["local"]), true);
    assert.equal(shouldExpandLocalForm(["plex", "local"]), false);
    assert.equal(shouldExpandLocalForm(["passkey", "local"]), false);
    assert.equal(shouldExpandLocalForm(["plex"]), false);
  });
});

describe("parseInviteInput", () => {
  it("extracts token from a full join link", () => {
    assert.equal(
      parseInviteInput("https://films.example.test/join?token=abc-123_XYZ"),
      "abc-123_XYZ",
    );
  });

  it("extracts token from a relative path or query string", () => {
    assert.equal(parseInviteInput("/join?token=tok42"), "tok42");
    assert.equal(parseInviteInput("?token=tok43"), "tok43");
    assert.equal(parseInviteInput("token=tok44"), "tok44");
  });

  it("accepts a raw invite token and rejects malformed paths", () => {
    assert.equal(parseInviteInput("  rawToken99  "), "rawToken99");
    assert.equal(parseInviteInput("https://films.example.test/join"), "");
    assert.equal(parseInviteInput("not a valid token"), "");
    assert.equal(parseInviteInput("/join/no-query"), "");
    assert.equal(parseInviteInput(""), "");
  });
});

describe("loginLede", () => {
  it("speaks to Plex-only households without multi-user jargon", () => {
    const lede = loginLede(["plex"]);
    assert.match(lede, /Plex account/i);
    assert.doesNotMatch(lede, /multi-user/i);
    assert.doesNotMatch(lede, /token/i);
  });

  it("keeps Plex as the suggested path when multiple methods exist", () => {
    const lede = loginLede(["local", "plex"]);
    assert.match(lede, /Plex/i);
    assert.doesNotMatch(lede, /multi-user/i);
  });

  it("stays generic when Plex is off", () => {
    const lede = loginLede(["local", "oidc"]);
    assert.doesNotMatch(lede, /Plex/i);
    assert.doesNotMatch(lede, /multi-user/i);
  });

  it("states what the product is before asking for sign-in (PRD-004)", () => {
    assert.match(LOGIN_PRODUCT_STATEMENT, /Projectionist is/i);
    for (const methods of [["plex"], ["local", "plex"], ["local", "oidc"]]) {
      assert.ok(loginLede(methods).startsWith(LOGIN_PRODUCT_STATEMENT));
    }
  });
});

describe("loginDoorDecision (UX-011)", () => {
  const household = { features: { multi_user_enabled: true } };

  it("sends a signed-in person to their page instead of the form", () => {
    assert.equal(
      loginDoorDecision({ features: household, me: { user: { id: "u1" } } }),
      "redirect",
    );
  });

  it("shows the form only when household mode has no session", () => {
    assert.equal(loginDoorDecision({ features: household, me: null }), "form");
    assert.equal(loginDoorDecision({ features: household, me: {} }), "form");
  });

  it("leaves the door in single-owner mode and goes to setup on first run", () => {
    assert.equal(
      loginDoorDecision({ features: { features: { multi_user_enabled: false } } }),
      "redirect",
    );
    assert.equal(
      loginDoorDecision({
        features: { ...household, setup_state: "setup" },
        me: { user: { id: "u1" } },
      }),
      "setup",
    );
  });
});
