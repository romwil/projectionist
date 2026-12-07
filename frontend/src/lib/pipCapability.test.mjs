import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  PIP_UNAVAILABLE_MESSAGE,
  hasNativePipSupport,
  isVideoInPiP,
  resolvePipCapability,
  togglePictureInPicture,
} from "./pipCapability.ts";

describe("pipCapability", () => {
  it("chooses standard when pictureInPictureEnabled and requestPictureInPicture are available", () => {
    const video = {
      requestPictureInPicture: () => Promise.resolve(),
      webkitSupportsPresentationMode: () => true,
      webkitSetPresentationMode: () => {},
    };
    const doc = { pictureInPictureEnabled: true };
    assert.equal(resolvePipCapability(video, doc), "standard");
    assert.equal(hasNativePipSupport(video, doc), true);
  });

  it("falls back to webkit when standard PiP is unavailable but webkitSupportsPresentationMode supports it", () => {
    const video = {
      webkitSupportsPresentationMode: (mode) => mode === "picture-in-picture",
      webkitSetPresentationMode: () => {},
    };
    const doc = { pictureInPictureEnabled: false };
    assert.equal(resolvePipCapability(video, doc), "webkit");
    assert.equal(hasNativePipSupport(video, doc), true);
  });

  it("falls back to shrink when neither standard nor webkit PiP is supported", () => {
    const video = {
      webkitSupportsPresentationMode: () => false,
      webkitSetPresentationMode: () => {},
    };
    const doc = { pictureInPictureEnabled: false };
    assert.equal(resolvePipCapability(video, doc), "shrink");
    assert.equal(hasNativePipSupport(video, doc), false);
  });

  it("respects disablePictureInPicture on the video element", () => {
    const video = {
      requestPictureInPicture: () => Promise.resolve(),
      disablePictureInPicture: true,
    };
    assert.equal(resolvePipCapability(video, { pictureInPictureEnabled: true }), "shrink");
  });

  it("calls requestPictureInPicture synchronously from the tap handler", () => {
    let calledSync = false;
    const video = {
      requestPictureInPicture: () => {
        calledSync = true;
        return Promise.resolve();
      },
    };
    const mode = togglePictureInPicture({
      video,
      doc: { pictureInPictureEnabled: true },
    });
    assert.equal(mode, "standard");
    assert.equal(calledSync, true);
  });

  it("calls webkitSetPresentationMode('picture-in-picture') synchronously on iPad Safari", () => {
    const calls = [];
    const video = {
      webkitSupportsPresentationMode: (mode) => mode === "picture-in-picture",
      webkitSetPresentationMode: (mode) => calls.push(mode),
    };
    const mode = togglePictureInPicture({
      video,
      doc: { pictureInPictureEnabled: false },
    });
    assert.equal(mode, "webkit");
    assert.deepEqual(calls, ["picture-in-picture"]);
  });

  it("falls back from rejected standard PiP to webkit presentation mode, else shrink + toast", async () => {
    const webkitCalls = [];
    const videoWithWebkit = {
      requestPictureInPicture: () => Promise.reject(new Error("NotSupportedError")),
      webkitSupportsPresentationMode: (m) => m === "picture-in-picture",
      webkitSetPresentationMode: (m) => webkitCalls.push(m),
    };
    let shrunk = 0;
    let message = "";
    togglePictureInPicture({
      video: videoWithWebkit,
      doc: { pictureInPictureEnabled: true },
      onShrink: () => {
        shrunk += 1;
      },
      onUnavailable: (msg) => {
        message = msg;
      },
    });
    await new Promise((r) => setTimeout(r, 0));
    assert.deepEqual(webkitCalls, ["picture-in-picture"]);
    assert.equal(shrunk, 0);
    assert.equal(message, "");

    const videoStandardOnly = {
      requestPictureInPicture: () => Promise.reject(new Error("NotAllowedError")),
    };
    togglePictureInPicture({
      video: videoStandardOnly,
      doc: { pictureInPictureEnabled: true },
      onShrink: () => {
        shrunk += 1;
      },
      onUnavailable: (msg) => {
        message = msg;
      },
    });
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(shrunk, 1);
    assert.equal(message, PIP_UNAVAILABLE_MESSAGE);
  });

  it("falls back to shrink + toast when PiP is completely unavailable (never a silent no-op)", () => {
    let shrunk = 0;
    let message = "";
    const mode = togglePictureInPicture({
      video: {},
      doc: { pictureInPictureEnabled: false },
      onShrink: () => {
        shrunk += 1;
      },
      onUnavailable: (msg) => {
        message = msg;
      },
    });
    assert.equal(mode, "shrink");
    assert.equal(shrunk, 1);
    assert.equal(message, PIP_UNAVAILABLE_MESSAGE);
  });

  it("tracks active PiP honestly for both standard and webkit modes and exits without shrinking", () => {
    const video = {
      webkitPresentationMode: "picture-in-picture",
      webkitSetPresentationMode: (mode) => {
        video.webkitPresentationMode = mode;
      },
    };
    assert.equal(isVideoInPiP(video, {}), true);
    let shrunk = 0;
    const result = togglePictureInPicture({
      video,
      doc: {},
      onShrink: () => {
        shrunk += 1;
      },
    });
    assert.equal(result, "exit");
    assert.equal(video.webkitPresentationMode, "inline");
    assert.equal(isVideoInPiP(video, {}), false);
    assert.equal(shrunk, 0);

    let exited = 0;
    const stdVideo = {};
    const doc = {
      pictureInPictureElement: stdVideo,
      exitPictureInPicture: () => {
        exited += 1;
        return Promise.resolve();
      },
    };
    assert.equal(isVideoInPiP(stdVideo, doc), true);
    assert.equal(togglePictureInPicture({ video: stdVideo, doc }), "exit");
    assert.equal(exited, 1);
  });
});
