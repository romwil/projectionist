import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { describePlexWebhookRow, formatManualWebhookExample } from "./plexWebhookAdmin.ts";

describe("describePlexWebhookRow", () => {
  it("shows Requires Plex Pass when plex_pass_webhooks is false", () => {
    const view = describePlexWebhookRow(
      {
        plex_connected: true,
        plex_pass_webhooks: false,
        registered: false,
        registered_origin: "",
        suggested_base_url: "http://192.168.1.50:8788",
        has_secret: false,
        last_seen_at: null,
        registered_at: null,
      },
      undefined,
      10_000,
    );
    assert.equal(view.pillLabel, "Requires Plex Pass");
    assert.equal(view.pillTone, "mut");
    assert.equal(view.canAutoConfigure, false);
    assert.match(view.metaLine, /Needs Plex Pass/);
    assert.match(view.metaLine, /event stream and polling/);
  });

  it("shows Registered with Re-register action when registered without events yet", () => {
    const view = describePlexWebhookRow(
      {
        plex_connected: true,
        plex_pass_webhooks: true,
        registered: true,
        registered_origin: "http://192.168.1.50:8788",
        suggested_base_url: "http://192.168.1.50:8788",
        has_secret: true,
        last_seen_at: null,
        registered_at: 9_500,
      },
      undefined,
      10_000,
    );
    assert.equal(view.pillLabel, "Registered");
    assert.equal(view.pillTone, "ok");
    assert.equal(view.isRegistered, true);
    assert.equal(view.canAutoConfigure, true);
    assert.equal(view.primaryActionLabel, "Re-register");
    assert.match(view.metaLine, /http:\/\/192\.168\.1\.50:8788/);
  });

  it("shows Active when events have been received", () => {
    const view = describePlexWebhookRow(
      {
        plex_connected: true,
        plex_pass_webhooks: true,
        registered: true,
        registered_origin: "http://192.168.1.50:8788",
        suggested_base_url: "http://192.168.1.50:8788",
        has_secret: true,
        last_seen_at: 9_880,
        registered_at: 9_000,
      },
      undefined,
      10_000,
    );
    assert.equal(view.pillLabel, "Active");
    assert.equal(view.pillTone, "ok");
    assert.match(view.metaLine, /Last event 2 min ago/);
  });

  it("shows one-click setup ready when Plex Pass is active and not yet registered", () => {
    const view = describePlexWebhookRow(
      {
        plex_connected: true,
        plex_pass_webhooks: true,
        registered: false,
        registered_origin: "",
        suggested_base_url: "http://192.168.1.50:8788",
        has_secret: false,
        last_seen_at: null,
        registered_at: null,
      },
      undefined,
      10_000,
    );
    assert.equal(view.pillLabel, "Not set up");
    assert.equal(view.canAutoConfigure, true);
    assert.equal(view.primaryActionLabel, "Set up automatically");
  });
});

describe("formatManualWebhookExample", () => {
  it("formats tokenized URL shape without leaking a real secret", () => {
    assert.equal(
      formatManualWebhookExample("http://192.0.2.10:8788/"),
      "http://192.0.2.10:8788/api/webhooks/plex/<secret>",
    );
    assert.equal(formatManualWebhookExample(""), "/api/webhooks/plex/<secret>");
  });
});
