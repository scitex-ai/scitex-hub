/**
 * A call that waits for the user's Confirm keeps its card across a reload, and
 * the files a step made are linked under the answer (rehearsal 6).
 */

import { describe, expect, it } from "vitest";

import { drawPendingConfirmations } from "@/components/_global-ai-chat/chat-mode";
import { appendReturnedFiles } from "@/components/_global-ai-chat/returned-files";

function pageWith(json: string): Document {
  return new DOMParser().parseFromString(
    `<body><script type="application/json" data-ai-pending-confirmations>${json}</script></body>`,
    "text/html",
  );
}

describe("pending confirmations after a reload", () => {
  it("draws each pending card once under the newest answer", () => {
    // Arrange
    const messagesEl = document.createElement("div");
    const last = document.createElement("div");
    messagesEl.appendChild(last);
    const token = "a".repeat(32);
    const doc = pageWith(
      JSON.stringify([
        {
          token,
          name: "記事を根拠つきで公開する",
          question: "公開しますか？",
          button: "実行する：記事を根拠つきで公開する",
          cancel: "キャンセル",
        },
      ]),
    );

    // Act
    drawPendingConfirmations(messagesEl, last, doc);
    drawPendingConfirmations(messagesEl, last, doc);

    // Assert
    // One card, with its Run and its Cancel.
    const cards = last.querySelectorAll(".stx-shell-ai-msg-confirm");
    const buttons = [...last.querySelectorAll("button")].map((b) => b.textContent);
    expect([cards.length, buttons, last.querySelector("span")?.textContent]).toEqual([
      1,
      ["実行する：記事を根拠つきで公開する", "キャンセル"],
      "公開しますか？",
    ]);
  });

  it("draws nothing when nothing waits", () => {
    // Arrange
    const messagesEl = document.createElement("div");

    // Act
    const host = drawPendingConfirmations(messagesEl, null, pageWith("[]"));

    // Assert
    expect([host, messagesEl.children.length]).toEqual([null, 0]);
  });
});

describe("files a step returned", () => {
  it("links a returned PDF under the answer unless the answer links it", () => {
    // Arrange
    const pdf = "/apps/seri/articles/2027-01/p44/v1/manuscript.pdf?project=a%2Fb";
    const plain = document.createElement("div");
    plain.innerHTML = '<div class="ai-md-segment">記事の PDF を作りました。</div>';
    const linked = document.createElement("div");
    linked.innerHTML = `<div class="ai-md-segment"><a href="${pdf}">PDF</a></div>`;

    // Act
    const added = [
      appendReturnedFiles(plain, new Set([pdf, "/apps/seri/runs/r1/"])),
      appendReturnedFiles(linked, new Set([pdf])),
    ];

    // Assert
    expect([added, plain.querySelector(".stx-shell-ai-msg-open")?.getAttribute("href")]).toEqual([
      [1, 0],
      pdf,
    ]);
  });
});
