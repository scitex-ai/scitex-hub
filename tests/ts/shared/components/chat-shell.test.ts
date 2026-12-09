import { expect, it } from "vitest";

import { startsShellMode } from "@/components/_global-ai-chat/chat-shell";
import { embedUrl } from "@/components/_site-dock/chat-float";

it("switches to the shell only on a fresh, unmodified leading !", () => {
  const bang = new KeyboardEvent("keydown", { key: "!", shiftKey: true });
  expect(startsShellMode(bang, "")).toBe(true);
  expect(startsShellMode(bang, "Draft")).toBe(false);
  expect(startsShellMode(bang, "!literal")).toBe(false);
  for (const change of [
    { altKey: true },
    { metaKey: true },
    { ctrlKey: true },
    { isComposing: true },
    { repeat: true },
    { key: "Tab" },
    { key: "Enter" },
  ]) {
    const event = new KeyboardEvent("keydown", { key: "!", ...change });
    expect(startsShellMode(event, "")).toBe(false);
  }
});

it("honors a keyboard event already handled by another component", () => {
  const bang = new KeyboardEvent("keydown", { key: "!", cancelable: true });
  bang.preventDefault();
  expect(startsShellMode(bang, "")).toBe(false);
});

it("carries the parent project's exact key into embedded chat", () => {
  const scope = (project?: string) =>
    new URL(
      embedUrl("/apps/writer/", "Writer", "light", project),
      location.origin,
    ).searchParams.get("project");
  expect(scope("owner/shared-study")).toBe("owner/shared-study");
  expect(scope("")).toBe("");
  expect(scope()).toBeNull();
});
