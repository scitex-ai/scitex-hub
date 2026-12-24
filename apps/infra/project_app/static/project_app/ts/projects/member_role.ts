/**
 * Settings > Collaborators and Guests: the role menu next to each person, and
 * removing somebody.
 *
 * Choosing a role saves it at once. The words come from the server, in the
 * language of the page. When the server refuses, or cannot be reached, the menu
 * goes back to the role that is saved.
 */

interface Answer {
  success: boolean;
  message: string;
  role?: string;
  /** Where to go when this page no longer holds. */
  next?: string;
}

type Control = HTMLSelectElement | HTMLButtonElement;

function say(control: Control, words: string, state: string): void {
  const status = document.getElementById(
    control.getAttribute("aria-describedby") || "",
  );
  if (!status) return;
  status.textContent = words;
  status.dataset.state = state;
}

/** Whether the person agrees; without a question they need not be asked. */
function agreed(control: Control): boolean {
  const question = control.dataset.msgConfirm;
  return !question || window.confirm(question);
}

async function send(
  control: Control,
  url: string,
  fields: Record<string, string>,
): Promise<Answer | null> {
  const token = document.querySelector<HTMLInputElement>(
    "[name=csrfmiddlewaretoken]",
  );
  say(control, "", "");
  control.disabled = true;
  try {
    const response = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": token ? token.value : "" },
      body: new URLSearchParams(fields),
    });
    const answer: Answer = await response.json();
    say(control, answer.message, answer.success ? "saved" : "refused");
    if (answer.success && answer.next) go(answer.next);
    return answer.success ? answer : null;
  } catch {
    // No connection, or a page instead of an answer (signed out meanwhile).
    say(control, control.dataset.msgFailed || "", "refused");
    return null;
  } finally {
    control.disabled = false;
  }
}

/** Another page, or this one again: a hash alone would not load it anew. */
function go(next: string): void {
  if (next === window.location.pathname) {
    window.location.hash = "collaborators";
    window.location.reload();
  } else {
    window.location.assign(next);
  }
}

async function saveRole(select: HTMLSelectElement): Promise<void> {
  if (agreed(select)) {
    const answer = await send(select, select.dataset.memberRoleUrl || "", {
      member: select.dataset.memberRole || "",
      role: select.value,
    });
    if (answer?.role) select.dataset.saved = answer.role;
  }
  select.value = select.dataset.saved || "";
  select.focus();
}

function remove(button: HTMLButtonElement): void {
  if (!agreed(button)) return;
  void send(button, button.dataset.memberRemoveUrl || "", {
    member: button.dataset.memberRemove || "",
  });
}

export function wireMemberRoles(root: ParentNode): void {
  root
    .querySelectorAll<HTMLSelectElement>("select[data-member-role]")
    .forEach((select) => {
      select.dataset.saved = select.value;
      select.addEventListener("change", () => void saveRole(select));
    });
  root
    .querySelectorAll<HTMLButtonElement>("button[data-member-remove]")
    .forEach((button) => {
      button.addEventListener("click", () => remove(button));
    });
}
