/**
 * The icon-only folder toggle in the workspace files tree has an accessible
 * name that follows its state (UX audit 2026-12-04, m4: Lighthouse
 * `button-name` failed on the project page for every `.wft-folder-toggle`).
 */
import { describe, expect, it } from "vitest";
import { TreeRenderer } from "@/components/workspace-files-tree/_TreeRenderer";

function renderer(expanded: Set<string>): TreeRenderer {
  const state = {
    getSelected: () => null,
    isExpanded: (p: string) => expanded.has(p),
    isTarget: () => false,
  };
  const filter = {
    filterTree: (items: unknown[]) => items,
    isDisabled: () => false,
    isInactive: () => false,
  };
  return new TreeRenderer({ projectSlug: "demo" } as never, state as never, filter as never);
}

const ITEMS = [
  {
    name: "data",
    path: "data",
    type: "directory",
    children: [{ name: "a.csv", path: "data/a.csv", type: "file" }],
  },
];

function mount(expanded: Set<string>): { r: TreeRenderer; toggle: HTMLButtonElement } {
  const r = renderer(expanded);
  document.body.innerHTML = r.render(ITEMS as never);
  const toggle = document.querySelector<HTMLButtonElement>(".wft-folder-toggle")!;
  return { r, toggle };
}

describe("workspace files tree folder toggle", () => {
  it("names a collapsed folder's toggle 'Expand folder <name>'", () => {
    const { toggle } = mount(new Set());
    expect(toggle.getAttribute("aria-label")).toBe("Expand folder data");
  });

  it("names an expanded folder's toggle 'Collapse folder <name>'", () => {
    const { toggle } = mount(new Set(["data"]));
    expect(toggle.getAttribute("aria-label")).toBe("Collapse folder data");
  });

  it("updates the name and aria-expanded when the folder is toggled in place", () => {
    const { r, toggle } = mount(new Set());
    r.updateFolderExpansion("data", true);
    expect([toggle.getAttribute("aria-label"), toggle.getAttribute("aria-expanded")]).toEqual([
      "Collapse folder data",
      "true",
    ]);
  });
});
