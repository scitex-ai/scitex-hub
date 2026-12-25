/**
 * 「資料を残して最初からやり直す」: the pane header's Start over button.
 *
 * Rendered only where the deployment allows it
 * (SCITEX_HUB_PROJECT_START_OVER_ENABLED) and for the owner or staff
 * (templates/global_base_partials/start_over_dialog.html). The dialog shows what
 * the server would take and what stays (hub.projects.start-over, dry run), takes
 * what is ticked, and brings back what was taken earlier (hub.start-overs).
 * Labels and reasons come translated from the server, the rest from the template.
 */

import { forgetPaneConversations, postToHub } from "./_ProjectReset";

export const START_OVER_URL = "/api/v1/hub/projects/start-over";
export const KEPT_URL = "/api/v1/hub/start-overs";

export interface Things {
  label: string;
  edited: boolean;
  paths: string[];
}

export interface Plan {
  goes: Things[];
  published: Things[];
  stays: { path: string; label: string; reason: string }[];
  others: string[];
  others_count: number;
  busy: string;
}

export interface KeptRun {
  id: string;
  at: string;
  until: string;
  labels: string[];
  count: number;
}

interface BroughtBack {
  beside: { label: string; name: string; put_at: string }[];
  beside_count: number;
}

const DATE: Intl.DateTimeFormatOptions = { dateStyle: "medium" };
const DATE_AND_TIME: Intl.DateTimeFormatOptions = {
  dateStyle: "medium",
  timeStyle: "short",
};

function shown(moment: string, how: Intl.DateTimeFormatOptions): string {
  const language = document.documentElement.lang || undefined;
  return new Intl.DateTimeFormat(language, how).format(new Date(moment));
}

export class StartOverDialog {
  private paths = new Map<HTMLInputElement, string[]>();

  constructor(
    private dialog: HTMLDialogElement,
    private reload: () => void = () => window.location.reload(),
  ) {
    this.part("close").addEventListener("click", () => this.dialog.close());
    this.part("go").addEventListener("click", () => void this.start());
    this.dialog.addEventListener("change", () => this.offerStart());
  }

  async open(): Promise<void> {
    this.say("");
    this.part("plan").hidden = true;
    this.go.disabled = true;
    this.dialog.showModal();
    const [plan, kept] = await Promise.all([
      postToHub(START_OVER_URL, { project: this.project, dry_run: true }),
      fetch(`${KEPT_URL}?project=${encodeURIComponent(this.project)}`, {
        credentials: "same-origin",
      }),
    ]);
    if (!plan.ok) return this.failed(plan.detail);
    this.showPlan(plan.data as unknown as Plan);
    if (!kept.ok) return this.failed(kept.statusText);
    this.showKept((await kept.json()).data as KeptRun[]);
  }

  showPlan(plan: Plan): void {
    this.paths.clear();
    this.part("goes").replaceChildren(
      ...plan.goes.map((things) => this.thing(things, true)),
    );
    if (!plan.goes.length) this.line("goes", this.text("msgNothing"));
    this.part("published").replaceChildren(
      ...plan.published.map((things) => this.thing(things, false)),
    );
    this.part("published-part").hidden = !plan.published.length;
    this.part("stays").replaceChildren();
    const others = plan.others.join(", ");
    const more = plan.others_count > plan.others.length ? ", …" : "";
    const rest = this.text("msgOthers");
    if (others) {
      this.folded("stays", `${rest} (${plan.others_count})`, others + more);
    } else {
      this.line("stays", rest);
    }
    for (const { path, reason } of plan.stays) {
      this.line("stays", `${path}: ${reason}`);
    }
    this.part("after").hidden = !plan.goes.length && !plan.published.length;
    this.part("plan").hidden = false;
    this.say(plan.busy);
    this.go.dataset.busy = plan.busy ? "true" : "";
    this.offerStart();
  }

  showKept(runs: KeptRun[]): void {
    this.part("kept-part").hidden = !runs.length;
    this.part("kept").replaceChildren(
      ...runs.map((run) => {
        const row = this.fromTemplate("run");
        const until = this.text("msgUntil").replace("{date}", shown(run.until, DATE));
        row.querySelector("[data-label]")!.textContent =
          `${shown(run.at, DATE_AND_TIME)}: ${run.labels.join(", ")}`;
        row.querySelector("[data-until]")!.textContent = until;
        row
          .querySelector("button")!
          .addEventListener("click", () => void this.bringBack(run.id));
        return row;
      }),
    );
  }

  async start(): Promise<void> {
    const done = await this.alone(() =>
      postToHub(START_OVER_URL, {
        project: this.project,
        confirm: this.project,
        paths: this.ticked(),
      }),
    );
    if (!done.ok) return this.failed(done.detail);
    forgetPaneConversations();
    this.reload();
  }

  async bringBack(run: string): Promise<void> {
    const done = await this.alone(() =>
      postToHub(`${KEPT_URL}/${encodeURIComponent(run)}/restore`, {
        project: this.project,
      }),
    );
    if (!done.ok) return this.failed(done.detail);
    const back = done.data as unknown as BroughtBack;
    if (!back.beside_count) return this.reload();
    // Something newer was there: say where the older files lie, then reload.
    this.part("plan").hidden = true;
    this.part("kept-part").hidden = true;
    this.go.hidden = true;
    this.part("close").textContent = this.text("msgClose");
    const more = back.beside_count > back.beside.length ? "\n…" : "";
    const places = back.beside
      .map(({ label, name, put_at }) => `${label || name}: ${put_at}`)
      .join("\n");
    this.say(`${this.text("msgBeside")}\n${places}${more}`);
    this.dialog.addEventListener("close", () => this.reload(), { once: true });
  }

  ticked(): string[] {
    return [...this.paths].flatMap(([box, paths]) => (box.checked ? paths : []));
  }

  /** Run one request with every button off, so that it cannot be sent twice. */
  private async alone<T>(request: () => Promise<T>): Promise<T> {
    const buttons = [...this.dialog.querySelectorAll("button")];
    const before = buttons.map((button) => button.disabled);
    buttons.forEach((button) => (button.disabled = true));
    try {
      return await request();
    } finally {
      buttons.forEach((button, i) => (button.disabled = before[i]));
    }
  }

  private thing(things: Things, ticked: boolean): HTMLElement {
    const row = this.fromTemplate("thing");
    const box = row.querySelector("input")!;
    box.checked = ticked;
    this.paths.set(box, things.paths);
    const count = things.paths.length;
    row.querySelector("[data-label]")!.textContent =
      count > 1 ? `${things.label} (${count})` : things.label;
    row.querySelector<HTMLElement>("[data-edited]")!.hidden = !things.edited;
    row.querySelector("[data-paths]")!.textContent = things.paths.join("\n");
    return row;
  }

  private fromTemplate(name: string): HTMLElement {
    const template = this.part(name) as unknown as HTMLTemplateElement;
    return template.content.firstElementChild!.cloneNode(true) as HTMLElement;
  }

  private line(list: string, text: string): void {
    const item = document.createElement("li");
    item.textContent = text;
    this.part(list).append(item);
  }

  private folded(list: string, title: string, text: string): void {
    const item = document.createElement("li");
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = title;
    details.append(summary, text);
    item.append(details);
    this.part(list).append(item);
  }

  private offerStart(): void {
    this.go.disabled = Boolean(this.go.dataset.busy) || !this.ticked().length;
  }

  private failed(detail: string): void {
    this.say(`${this.text("msgFailed")} ${detail}`);
  }

  private say(text: string): void {
    const status = this.part("status");
    status.textContent = text;
    status.hidden = !text;
    if (text) status.scrollIntoView?.({ block: "nearest" });
  }

  private part(name: string): HTMLElement {
    return this.dialog.querySelector<HTMLElement>(`[data-start-over="${name}"]`)!;
  }

  private text(name: string): string {
    return this.dialog.dataset[name] ?? "";
  }

  private get go(): HTMLButtonElement {
    return this.part("go") as HTMLButtonElement;
  }

  private get project(): string {
    return this.text("project");
  }
}

export function wireStartOver(root: ParentNode = document): void {
  const button = root.querySelector<HTMLButtonElement>("button[data-start-over-open]");
  const dialog = document.querySelector<HTMLDialogElement>("#start-over-dialog");
  if (!button || !dialog || button.dataset.wired) return;
  button.dataset.wired = "1";
  // Out of the pane: a hidden or transformed pane would hide or clip it.
  document.body.append(dialog);
  const opened = new StartOverDialog(dialog);
  button.addEventListener("click", () => void opened.open());
}
