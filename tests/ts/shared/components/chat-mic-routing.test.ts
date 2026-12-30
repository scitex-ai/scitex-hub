import { afterEach, expect, it, vi } from "vitest";
import { describeChatMic, toggleChatMic } from "@/components/_global-ai-chat/mic-toggle";
import type { VoiceRecorder } from "@/components/_global-ai-chat/recorder";

afterEach(() => {
  vi.unstubAllGlobals();
});

it("uses the Hub's local Whisper route even when the browser offers dictation", () => {
  const constructBrowserRecognition = vi.fn();
  vi.stubGlobal("SpeechRecognition", constructBrowserRecognition);
  vi.stubGlobal("MediaRecorder", class {});
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia: vi.fn() } });
  const recorder = { isRecording: false, start: vi.fn() } as unknown as VoiceRecorder;
  const button = document.createElement("button");
  const input = document.createElement("textarea");

  describeChatMic(button);
  toggleChatMic(recorder, input, button, () => "ggml-base");

  expect(recorder.start).toHaveBeenCalledOnce();
  expect(constructBrowserRecognition).not.toHaveBeenCalled();
  expect(button.getAttribute("aria-description")).toContain("Whisper");
});
