/**
 * Settings > Collaborators and Guests: the role menu next to each person.
 *
 * Choosing a role saves it at once. The words come from the server, in the
 * language of the page. When the server refuses, or cannot be reached, the menu
 * goes back to the role that is saved.
 */

async function save(select: HTMLSelectElement): Promise<void> {
  const status = document.getElementById(
    select.getAttribute("aria-describedby") || "",
  );
  const say = (words: string, state: string): void => {
    if (!status) return;
    status.textContent = words;
    status.dataset.state = state;
  };
  const token = document.querySelector<HTMLInputElement>(
    "[name=csrfmiddlewaretoken]",
  );

  say("", "");
  select.disabled = true;
  try {
    const response = await fetch(select.dataset.memberRoleUrl || "", {
      method: "POST",
      credentials: "same-origin",
      headers: { "X-CSRFToken": token ? token.value : "" },
      body: new URLSearchParams({
        member: select.dataset.memberRole || "",
        role: select.value,
      }),
    });
    const answer = await response.json();
    if (response.ok && answer.success) select.dataset.saved = answer.role;
    say(answer.message, response.ok ? "saved" : "refused");
  } catch {
    // No connection, or a page instead of an answer (signed out meanwhile).
    say(select.dataset.msgFailed || "", "refused");
  } finally {
    select.value = select.dataset.saved || "";
    select.disabled = false;
    select.focus();
  }
}

export function wireMemberRoles(root: ParentNode): void {
  root
    .querySelectorAll<HTMLSelectElement>("select[data-member-role]")
    .forEach((select) => {
      select.dataset.saved = select.value;
      select.addEventListener("change", () => void save(select));
    });
}
