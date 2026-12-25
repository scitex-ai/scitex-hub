import { afterEach, describe, expect, it, vi } from "vitest";
import { speakText } from "@/components/_global-ai-chat/speech";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Hub chat speech", () => {
  it("chooses a local device voice after the offline server is unavailable", async () => {
    const fallback = vi.fn();
    const remote = { lang: "en-US", localService: false };
    const local = { lang: "en-US", localService: true };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 }));
    vi.stubGlobal("speechSynthesis", { getVoices: () => [remote, local], speak: fallback, cancel: vi.fn() });
    vi.stubGlobal("SpeechSynthesisUtterance", class {
      constructor(public readonly text: string) {}
    });

    await speakText("Synthetic local speech check", "csrf");
    expect(fallback).toHaveBeenCalledOnce();
    expect(fallback.mock.calls[0][0].voice).toBe(local);
  });

  it("does not fall back to a remote browser voice", async () => {
    const fallback = vi.fn();
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("Synthetic local failure")));
    vi.stubGlobal("speechSynthesis", {
      getVoices: () => [{ lang: "en-US", localService: false }],
      speak: fallback,
    });

    expect(await speakText("Synthetic local speech check", "csrf")).toBeNull();
    expect(fallback).not.toHaveBeenCalled();
  });
});
