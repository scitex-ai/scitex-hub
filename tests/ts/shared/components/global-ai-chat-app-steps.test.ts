/**
 * App steps in the assistant pane: each step shows how it ended and links its
 * result; a delete/overwrite waits for the user's Confirm; a failed answer
 * shows the server's sentence (in the user's language) with a Retry button.
 * Confirm and Retry both send the next message up to the chat.
 */

import { describe, expect, it } from "vitest";

import { processStream } from "@/components/_global-ai-chat/stream-handler";
import {
  STEP_DONE_EVENT,
  type StepDoneDetail,
} from "@/components/_global-ai-chat/step-events";
import {
  type ResendDetail,
  appendCopyButton,
  onResend,
} from "@/components/_global-ai-chat/message-actions";
import { linkifyText } from "@/components/_global-ai-chat/markdown-render";

function sse(events: object[]): Response {
  const body = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("");
  return new Response(`${body}data: [DONE]\n\n`);
}

async function render(
  events: object[],
  prompt = "",
): Promise<{ messagesEl: HTMLElement; msgEl: HTMLElement }> {
  const messagesEl = document.createElement("div");
  const msgEl = document.createElement("div");
  messagesEl.appendChild(msgEl);
  await processStream(sse(events), msgEl, {
    messagesEl,
    modelBadge: null,
    historyScope: "",
    speak: () => undefined,
    autoSpeak: false,
    scrollIfNeeded: () => undefined,
    prompt,
  });
  return { messagesEl, msgEl };
}

describe("assistant app steps", () => {
  it("marks each step with its status and links its result page", async () => {
    // Arrange
    const events = [
      { type: "tool_start", name: "Run survey" },
      {
        type: "tool_end",
        name: "Run survey",
        status: "ok",
        duration_ms: 1200,
        url: "/apps/seri/runs/r1/?project=a/b",
      },
      { type: "tool_start", name: "Publish" },
      { type: "tool_end", name: "Publish", status: "failed", duration_ms: 0 },
      { type: "chunk", text: "Done." },
    ];

    // Act
    const { msgEl } = await render(events);

    // Assert
    const tags = [...msgEl.querySelectorAll<HTMLElement>(".stx-shell-ai-tool-tag")];
    const link = msgEl.querySelector<HTMLAnchorElement>(".stx-shell-ai-msg-open");
    expect([
      tags.map((t) => [t.dataset.status, t.textContent]),
      link?.getAttribute("href"),
    ]).toEqual([
      [
        ["ok", "Run survey · done 1.2 s"],
        ["failed", "Publish · failed"],
      ],
      "/apps/seri/runs/r1/?project=a/b",
    ]);
  });

  it("asks before a destructive step and sends the token on Confirm", async () => {
    // Arrange
    const { messagesEl, msgEl } = await render([
      { type: "tool_start", name: "Delete a figure" },
      { type: "confirm", token: "tok-123", name: "Delete a figure" },
      {
        type: "tool_end",
        name: "Delete a figure",
        status: "needs_confirmation",
        duration_ms: 0,
      },
    ]);
    const received: ResendDetail[] = [];
    onResend(messagesEl, (detail) => received.push(detail));
    const button = msgEl.querySelector<HTMLButtonElement>(
      ".stx-shell-ai-msg-confirm button",
    );

    // Act
    button?.click();

    // Assert
    expect([received, button?.disabled]).toEqual([
      [{ prompt: "Confirm: Delete a figure", confirmToken: "tok-123" }],
      true,
    ]);
  });

  it("shows the server's sentence with a Retry that resends the message", async () => {
    // Arrange
    const sentence = "AI サービスが混み合っています。約 3 秒後にもう一度お試しください。";
    const { messagesEl } = await render(
      [
        {
          type: "error",
          error: sentence,
          message: sentence,
          category: "rate_limited",
          retry: true,
          retry_label: "再試行",
        },
      ],
      "1 月号の p.44 を作って",
    );
    const received: ResendDetail[] = [];
    onResend(messagesEl, (detail) => received.push(detail));
    const errEl = messagesEl.querySelector<HTMLElement>(".stx-shell-ai-msg.error");
    const retry = errEl?.querySelector<HTMLButtonElement>("[data-retry]");

    // Act
    retry?.click();

    // Assert
    expect([
      errEl?.textContent?.startsWith(sentence),
      retry?.textContent,
      received,
    ]).toEqual([true, "再試行", [{ prompt: "1 月号の p.44 を作って" }]]);
  });

  it("names a step by its short title and keeps the summary on hover", async () => {
    // Arrange
    const summary =
      "p.44 経済指標を一括で作る。One call for the whole p.44 article of an issue.";

    // Act
    const { msgEl } = await render([
      { type: "tool_start", name: "p.44 経済指標を一括で作る", summary },
      {
        type: "tool_end",
        name: "p.44 経済指標を一括で作る",
        status: "ok",
        duration_ms: 8800,
      },
    ]);

    // Assert
    const tag = msgEl.querySelector<HTMLElement>(".stx-shell-ai-tool-tag");
    expect([tag?.textContent, tag?.title]).toEqual([
      "p.44 経済指標を一括で作る · done 8.8 s",
      summary,
    ]);
  });

  it("tells the page a finished app operation, so it can refresh", async () => {
    // Arrange
    const seen: StepDoneDetail[] = [];
    const listener = (e: Event) => seen.push((e as CustomEvent<StepDoneDetail>).detail);
    window.addEventListener(STEP_DONE_EVENT, listener);
    const ended = {
      type: "tool_end",
      name: "p.44 経済指標を一括で作る",
      duration_ms: 8800,
      package: "seri",
      operation: "seri.articles.build",
      project: "owner/demo",
    };

    // Act: one ok step, one failed step.
    await render([
      { type: "tool_start", name: ended.name },
      { ...ended, status: "ok" },
      { type: "tool_start", name: ended.name },
      { ...ended, status: "failed" },
    ]);
    window.removeEventListener(STEP_DONE_EVENT, listener);

    // Assert
    expect(seen).toEqual([
      { package: "seri", operation: "seri.articles.build", project: "owner/demo" },
    ]);
  });
});

describe("assistant answers in the page language", () => {
  it("links a PDF path a tool returned, leaving prose and code blocks alone", () => {
    // Arrange
    const el = document.createElement("div");
    el.innerHTML =
      "<p>PDF: /apps/seri/articles/2027-01/v1/manuscript.pdf?project=a%2Fb。続き</p>" +
      "<pre>/apps/not/linked</pre><p>See https://example.org/x.</p>";

    // Act
    const made = linkifyText(el);

    // Assert
    const links = [...el.querySelectorAll("a")].map((a) => a.getAttribute("href"));
    expect([made, links]).toEqual([
      2,
      [
        "/apps/seri/articles/2027-01/v1/manuscript.pdf?project=a%2Fb",
        "https://example.org/x",
      ],
    ]);
  });

  it("labels the copy icon from the page's catalogue (Japanese page)", () => {
    // Arrange: the words Django rendered from the ja catalogue.
    document.body.innerHTML =
      '<span hidden data-ai-copy-words data-copy="コピー" data-copied="コピーしました"></span>';
    const msg = document.createElement("div");

    // Act
    appendCopyButton(msg, "回答");
    const button = msg.querySelector<HTMLButtonElement>(".stx-shell-ai-msg-copy");
    document.body.innerHTML = "";

    // Assert
    expect([
      button?.textContent,
      button?.title,
      button?.getAttribute("aria-label"),
      button?.querySelector("i")?.className,
    ]).toEqual(["", "コピー", "コピー", "fas fa-copy"]);
  });
});

describe("a busy AI service is waited out", () => {
  it("shows one waiting line, gone once the answer comes, and no Retry", async () => {
    // Arrange
    const note = "少しお待ちください（混み合っています）…";
    const events = [
      { type: "waiting", seconds: 2.3, text: note },
      { type: "waiting", seconds: 4.3, text: note },
      { type: "chunk", text: "できました。" },
    ];

    // Act
    const { messagesEl, msgEl } = await render(events, "作って");

    // Assert
    expect([
      msgEl.querySelectorAll(".stx-shell-ai-waiting").length,
      msgEl.textContent?.includes("できました。"),
      messagesEl.querySelector(".stx-shell-ai-msg.error"),
    ]).toEqual([0, true, null]);
  });

  it("keeps the waiting line up while only waits have arrived", async () => {
    // Arrange
    const note = "少しお待ちください（混み合っています）…";

    // Act
    const { msgEl } = await render([{ type: "waiting", seconds: 2, text: note }]);

    // Assert
    expect(
      [...msgEl.querySelectorAll(".stx-shell-ai-waiting")].map((e) => e.textContent),
    ).toEqual([note]);
  });
});


describe("links and confirmations say what they are", () => {
  it("shows a file link by its name and keeps the address", async () => {
    // Arrange
    const { linkLabel } = await import("@/components/_global-ai-chat/markdown-render");
    const box = document.createElement("div");
    box.textContent = "PDF: /apps/seri/articles/2027-01/p44/v1/manuscript.pdf?project=a%2Fb";

    // Act
    linkifyText(box);

    // Assert
    const a = box.querySelector("a");
    expect([
      a?.textContent,
      a?.getAttribute("href"),
      linkLabel("/apps/seri/runs/r1/?project=a/b"),
    ]).toEqual([
      "manuscript.pdf",
      "/apps/seri/articles/2027-01/p44/v1/manuscript.pdf?project=a%2Fb",
      "/apps/seri/runs/r1/?project=a/b",
    ]);
  });

  it("asks with the server's sentence and button text", async () => {
    // Arrange
    const events = [
      {
        type: "confirm",
        token: "t".repeat(32),
        name: "記事を根拠つきで公開する",
        question: "「記事を根拠つきで公開する」を実行すると、結果がほかの人にも見えるようになります。実行しますか？",
        button: "実行する：記事を根拠つきで公開する",
      },
    ];

    // Act
    const { msgEl } = await render(events, "公開して");

    // Assert
    const box = msgEl.querySelector(".stx-shell-ai-msg-confirm");
    expect([box?.querySelector("span")?.textContent, box?.querySelector("button")?.textContent]).toEqual([
      "「記事を根拠つきで公開する」を実行すると、結果がほかの人にも見えるようになります。実行しますか？",
      "実行する：記事を根拠つきで公開する",
    ]);
  });
});


describe("links leave the panel's frame", () => {
  it("opens files in a new tab and pages in the main window when embedded", async () => {
    // Arrange
    const { sameSiteTarget } = await import("@/components/_global-ai-chat/markdown-render");

    // Act
    const targets = [
      sameSiteTarget("/apps/seri/articles/2027-01/p44/v1/manuscript.pdf?project=a%2Fb", true),
      sameSiteTarget("/apps/live-paper/?project=a/b", true),
      sameSiteTarget("/apps/live-paper/?project=a/b", false),
      sameSiteTarget("/apps/seri/x.csv", false),
    ];

    // Assert
    expect(targets).toEqual(["_blank", "_top", "", "_blank"]);
  });

  it("names a step's file link by the step and the file, and opens it outside", async () => {
    // Arrange
    const { appendOpenLink } = await import("@/components/_global-ai-chat/message-actions");
    const msgEl = document.createElement("div");

    // Act
    appendOpenLink(msgEl, "/apps/seri/articles/v1/manuscript.pdf?project=a%2Fb", "記事を作る");

    // Assert
    const a = msgEl.querySelector("a");
    expect([a?.textContent, a?.target, a?.rel]).toEqual([
      "記事を作る（manuscript.pdf）↗",
      "_blank",
      "noopener",
    ]);
  });

  it("names the file once when the label is already the file's name", async () => {
    // Arrange
    const { appendOpenLink } = await import("@/components/_global-ai-chat/message-actions");
    const msgEl = document.createElement("div");

    // Act
    appendOpenLink(msgEl, "/a/b/blob/data/shihyo202612.xlsx", "shihyo202612.xlsx");

    // Assert
    expect(msgEl.querySelector("a")?.textContent).toBe("shihyo202612.xlsx ↗");
  });
});


describe("made-up hosts", () => {
  it("keeps returned links, moves app paths to this site, unlinks the rest", async () => {
    // Arrange
    const { guardLinks } = await import("@/components/_global-ai-chat/markdown-render");
    const box = document.createElement("div");
    box.innerHTML =
      '<a href="https://your-domain.com/apps/live-paper/?project=a/b">paper</a> ' +
      '<a href="https://www.e-stat.go.jp/x">source</a> ' +
      '<a href="https://made-up.example/report">report</a> ' +
      '<a href="/apps/seri/">SERI</a>';

    // Act
    guardLinks(box, new Set(["https://www.e-stat.go.jp/x"]));

    // Assert
    expect([...box.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual([
      "/apps/live-paper/?project=a/b",
      "https://www.e-stat.go.jp/x",
      "/apps/seri/",
    ]);
    expect(box.textContent).toContain("report");
  });
});
