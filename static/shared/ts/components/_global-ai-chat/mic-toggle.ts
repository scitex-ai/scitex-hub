/** Prefer local Whisper on the Hub server. Devices without capture can use offline dictation. */

import { getCsrfToken } from "../../utils/csrf";
import {
  detectVoiceInputEnv,
  toggleVoiceInput,
  voiceInputMessage,
} from "../voice-input";
import type { VoiceRecorder } from "./recorder";

function supportsMicrophoneCapture(): boolean {
  return typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
}

export function describeChatMic(button: HTMLButtonElement | null): void {
  if (!button) return;
  const ja = (document.documentElement.lang ?? "").startsWith("ja");
  const description = supportsMicrophoneCapture()
    ? (ja ? "音声認識はこのHubサーバー内のWhisperで処理します。" : "This Hub server transcribes audio locally using Whisper.")
    : (ja ? "音声認識は対応する端末内で処理します。" : "Speech recognition runs on this device when supported.");
  button.title = description;
  button.setAttribute("aria-description", description);
}

export function toggleChatMic(
  recorder: VoiceRecorder | null,
  inputEl: HTMLTextAreaElement | null,
  micBtn: HTMLButtonElement | null,
  getModel: () => string,
): void {
  if (recorder?.isRecording) {
    recorder.stop();
    return;
  }
  if (!inputEl || !micBtn) return;
  const env = detectVoiceInputEnv();
  if (!supportsMicrophoneCapture() || !recorder) {
    toggleVoiceInput(inputEl, micBtn, env);
    return;
  }
  void recorder.start(
    () => getCsrfToken(),
    (text) => {
      const cur = inputEl.value.trim();
      inputEl.value = cur ? `${cur} ${text}` : text;
      inputEl.dispatchEvent(new Event("input"));
      inputEl.focus();
    },
    getModel,
    () => env.toast(voiceInputMessage("denied", env.lang)),
    () => env.toast(voiceInputMessage("serviceUnavailable", env.lang)),
  );
}
