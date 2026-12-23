/**
 * sessions-panel.ts tabName: a conversation's tab names the conversation, not
 * only the project that all of them share.
 */

import { describe, expect, it } from "vitest";
import { tabName } from "@/components/_global-ai-chat/sessions-panel";

describe("the name on a conversation's tab", () => {
  it("is the first question when the title is only the project", () => {
    const session = { title: "lab/genes", preview: "1月号の経済指標を作って" };
    expect(tabName(session)).toBe("1月号の経済指標を作って");
  });

  it("is cut when the first question is long", () => {
    const session = { title: "C3", preview: "熱海市の人口と産業の変化を十年分の統計で比べて図にしてください" };
    expect(tabName(session)).toBe("熱海市の人口と産業の変化を十年分の統計で比べて…");
  });

  it("stays the title the user gave", () => {
    const session = { title: "January issue", preview: "make the article" };
    expect(tabName(session)).toBe("January issue");
  });

  it("stays the project before the first question", () => {
    expect(tabName({ title: "lab/genes", preview: "" })).toBe("lab/genes");
  });
});
