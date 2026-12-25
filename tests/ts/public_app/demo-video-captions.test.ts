/** Captions that are in the picture are not shown a second time as a track (static/public_app/js/demo-video-player.js). */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { expect, it } from "vitest";

const SCRIPT = readFileSync(
  resolve("apps/infra/public_app/static/public_app/js/demo-video-player.js"),
  "utf-8",
);

/** The player on a page, switched to Japanese; returns the caption tracks. */
function switchToJapanese(captionsBurnedIn: boolean, initialMode: TextTrackMode) {
  const languages = ["en", "ja"].map((code) => ({
    code,
    captionCode: code,
    label: code,
    src: `/guide.${code}.mp4`,
    captions: `/guide.${code}.vtt`,
    captionsBurnedIn,
  }));
  document.body.innerHTML = `
    <video id="demo-video" data-default-language="en"></video>
    <button data-demo-lang="ja"></button>`;
  const video = document.querySelector("video")!;
  video.dataset.languages = JSON.stringify(languages);
  const tracks = ["en", "ja"].map((language) => ({ language, mode: "disabled" }));
  // jsdom has neither text tracks nor media loading.
  Object.defineProperty(video, "textTracks", { value: tracks });
  video.load = () => {};
  new Function(SCRIPT)();
  tracks[0].mode = initialMode;
  document.querySelector("button")!.click();
  video.dispatchEvent(new Event("loadedmetadata"));
  return tracks;
}

it("leaves the track off after a language switch when the picture has the captions", () => {
  // Arrange
  const burnedIn = true;
  // Act
  const tracks = switchToJapanese(burnedIn, "disabled");
  // Assert
  expect(tracks.map((track) => track.mode)).toEqual(["disabled", "disabled"]);
});

it("keeps the track on after a language switch when the viewer had turned it on", () => {
  // Arrange
  const burnedIn = true;
  // Act
  const tracks = switchToJapanese(burnedIn, "showing");
  // Assert
  expect(tracks.map((track) => track.mode)).toEqual(["disabled", "showing"]);
});

it("shows the track of the chosen language when the picture has no captions", () => {
  // Arrange
  const burnedIn = false;
  // Act
  const tracks = switchToJapanese(burnedIn, "disabled");
  // Assert
  expect(tracks.map((track) => track.mode)).toEqual(["disabled", "showing"]);
});
