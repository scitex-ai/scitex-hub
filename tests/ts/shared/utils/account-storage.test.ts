/** A browser's kept words belong to the account that wrote them. */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

function signIn(id?: string): void {
  if (id) document.body.dataset.accountId = id;
  else delete document.body.dataset.accountId;
}

beforeEach(() => {
  localStorage.clear();
  vi.resetModules();
});
afterEach(() => signIn());

describe("text kept in the browser", () => {
  it("is not shown to the next account on the same computer", async () => {
    // Arrange
    const { saveMessage, loadMessages } = await import("@/components/_global-ai-chat/storage");
    const { pushHistory, loadHistory } = await import("@/components/_global-ai-chat/history");
    signIn("1");
    saveMessage({ role: "user", text: "the first user's words" });
    pushHistory([], "the first user's words");
    // Act
    signIn("2");
    const seen = [loadMessages(), loadHistory()];
    signIn("1");
    const own = [loadMessages().length, loadHistory().length];
    // Assert
    expect([seen, own]).toEqual([[[], []], [1, 1]]);
  });

  it("typed into a field is recalled only by the one who typed it", async () => {
    // Arrange: one tab, never closed.
    await import("@/utils/input-history"); // listens from then on
    document.body.innerHTML = '<input id="search" type="text">';
    const field = document.querySelector<HTMLInputElement>("#search")!;
    const press = (key: string): void => {
      field.focus();
      field.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
    };
    signIn("1");
    field.value = "salary of the mayor";
    press("Enter");
    // Act
    const recalled = ["2", "1"].map((account) => {
      signIn(account);
      field.value = "";
      press("ArrowUp");
      return field.value;
    });
    document.body.innerHTML = "";
    // Assert
    expect(recalled).toEqual(["", "salary of the mayor"]);
  });

  it("searched for in Scholar stays with the one who searched", async () => {
    // Arrange
    localStorage.setItem("scitex_search_history", '["old words"]');
    const { SearchHistoryManager } = await import(
      "../../../../apps/workspace/scholar_app/static/scholar_app/ts/search/_SearchHistoryManager"
    );
    signIn("1");
    new SearchHistoryManager().addQuery("a rare disease");
    // Act
    const kept = ["2", "1"].map((account) => {
      signIn(account);
      return JSON.parse(localStorage.getItem(`scitex_search_history@${account}`) ?? "[]");
    });
    // Assert
    expect([kept, localStorage.getItem("scitex_search_history")]).toEqual([
      [[], ["a rare disease"]],
      null,
    ]);
  });

  it("from before, without an owner, is removed", async () => {
    // Arrange
    const old = ["scitex_ai_conversation", "scitex_ai_history", "scitex:input-history:chat-input"];
    for (const key of old) localStorage.setItem(key, "[]");
    localStorage.setItem("theme", "dark");
    // Act
    await import("@/components/_global-ai-chat/storage");
    await import("@/components/_global-ai-chat/history");
    await import("@/utils/input-history");
    // Assert
    expect(Object.keys(localStorage)).toEqual(["theme"]);
  });

  it("goes with the account of the page to the server", async () => {
    // Arrange
    const { accountHeader } = await import("@/utils/account-storage");
    // Act
    signIn("7");
    const signedIn = accountHeader();
    signIn();
    // Assert
    expect([signedIn, accountHeader()]).toEqual([{ "X-Page-Account": "7" }, {}]);
  });
});
