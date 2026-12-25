/**
 * Tools left out of a turn are shown as one neutral line before the answer
 * (ADR-0005 D2: never silent), and not repeated while nothing changes.
 */

import { describe, expect, it } from "vitest";

import {
  UNAVAILABLE_CLASS,
  showUnavailable,
} from "@/components/_global-ai-chat/unavailable-note";

function answerIn(box: HTMLElement): HTMLElement {
  const msg = document.createElement("div");
  msg.className = "stx-shell-ai-msg assistant";
  box.appendChild(msg);
  return msg;
}

describe("the unavailable line", () => {
  it("is shown before the answer, once per change of what is unavailable", () => {
    // Arrange
    const box = document.createElement("div");
    const noProject = "No project is selected, so the assistant cannot use: List files.";
    const readOnly = "You can only view this project, so the assistant cannot use: Create a file.";

    // Act
    const first = answerIn(box);
    const added = [
      showUnavailable(box, first, noProject),
      showUnavailable(box, answerIn(box), noProject),
      showUnavailable(box, answerIn(box), readOnly),
      showUnavailable(box, answerIn(box), "   "),
    ];

    // Assert
    const notes = [...box.querySelectorAll<HTMLElement>(`.${UNAVAILABLE_CLASS}`)];
    expect({
      added,
      texts: notes.map((n) => n.textContent),
      beforeFirstAnswer: box.firstElementChild === notes[0],
      role: notes[0].getAttribute("role"),
      looksLikeANote: notes[0].classList.contains("note"),
    }).toEqual({
      added: [true, false, true, false],
      texts: [noProject, readOnly],
      beforeFirstAnswer: true,
      role: "status",
      looksLikeANote: true,
    });
  });
});
