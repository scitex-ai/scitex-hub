/**
 * Text-to-speech utilities for the AI Agent panel.
 * Uses offline Hub speech, or a voice explicitly supplied by the device.
 */

import { API_URLS } from "../../utils/api-urls";

export function cleanForSpeech(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " code block. ")
    .replace(/`[^`]+`/g, "")
    .replace(/\*\*?([^*]+)\*\*?/g, "$1")
    .replace(/#+\s*/g, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " link ")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Speak text via server TTS and return the playing Audio element so the
 * caller can stop it on demand. Device speech uses only a declared local voice.
 */
export async function speakText(
  text: string,
  csrf: string,
): Promise<HTMLAudioElement | null> {
  const clean = cleanForSpeech(text);
  if (!clean) return null;

  try {
    const r = await fetch(API_URLS.llm.tts, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrf,
      },
      body: JSON.stringify({ text: clean }),
    });
    if (!r.ok) throw new Error(`TTS ${r.status}`);
    const url = URL.createObjectURL(await r.blob());
    const audio = new Audio(url);
    audio.onended = () => URL.revokeObjectURL(url);
    await audio.play();
    return audio;
  } catch {
    if ("speechSynthesis" in window) {
      const voices = window.speechSynthesis.getVoices().filter((voice) => voice.localService === true);
      const locale = (document.documentElement.lang || "en").split("-")[0];
      const voice = voices.find((candidate) => candidate.lang.split("-")[0] === locale) ?? voices[0];
      if (voice) {
        const utterance = new SpeechSynthesisUtterance(clean);
        utterance.voice = voice;
        utterance.lang = voice.lang;
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(utterance);
      }
    }
    return null;
  }
}
