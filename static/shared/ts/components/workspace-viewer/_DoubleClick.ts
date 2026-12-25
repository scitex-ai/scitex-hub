/**
 * A double click switches between the two sides of a file: with the right
 * button on its content, with either button on its name.
 */

const AT_MOST_MS = 400;

function onSecondRightClick(act: () => void): (event: MouseEvent) => void {
  let last = 0;
  return (event) => {
    const now = Date.now();
    if (now - last >= AT_MOST_MS) {
      last = now;
      return;
    }
    last = 0;
    event.preventDefault();
    event.stopPropagation();
    act();
  };
}

export function wireDoubleClick(
  contents: (HTMLElement | null)[],
  names: HTMLElement,
  toggle: () => void,
): void {
  const onContent = onSecondRightClick(toggle);
  for (const content of contents) {
    content?.addEventListener("contextmenu", onContent, true);
  }
  const isName = (event: Event): boolean =>
    (event.target as HTMLElement).closest(".ws-viewer-tab") !== null;
  names.addEventListener("dblclick", (event) => {
    if (!isName(event)) return;
    event.preventDefault();
    toggle();
  });
  const onName = onSecondRightClick(toggle);
  names.addEventListener("contextmenu", (event) => {
    if (isName(event)) onName(event);
  });
}
