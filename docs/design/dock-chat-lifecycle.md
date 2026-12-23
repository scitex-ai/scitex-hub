# Agent panel lifecycle

One place for the agent on every page. The dock's Chat button and the edge
launcher open the same panel; it is an iframe of the canonical
`/chat/?embed=1` route, given the page under it as
`embedUrl(current pathname, document title, effective theme)` (`chat-float.ts`).

## Where it sits

| Viewport | Form | Size |
|---|---|---|
| 1024px and wider | Side panel on the right. The page is narrowed by the panel's width; nothing of the page sits under it. | 380px by default, 320 to 720px by dragging the left edge (arrow keys on the edge; double-click resets). The page always keeps 560px. |
| Narrower | Bottom sheet. | Peek (about 30% of the height: the composer) or tall (86%). The header's arrow switches; dragging the header up or down does the same, and down from peek dismisses. |

Collapsed, the panel is a small launcher: a tab on the panel's edge, or on a
narrow screen a circle beside the dock pill. One press restores
it. Sizes and the page-name rule are pure functions in
`_site-dock/agent-panel-state.ts`; the DOM controller is
`_site-dock/chat-panel.ts`.

The side panel narrows the page through `html.stx-agent-side` and
`--stx-agent-panel-width`: the body gets a right margin and
`--site-content-max-width` (the centred content frame) is set to the width that
is left. On a sheet, `html.stx-agent-sheet` lifts the bottom-docked dock above
the peeking sheet and hides it under the tall one.

## What is remembered

`localStorage["stx-agent-panel"]` holds `{open, width, sheet}` per browser, so
the side panel is as the user left it on the next page and the next visit.
`open` is about the side panel only: the sheet lies over the page, so on a
narrow screen every page starts with it closed. No server model is involved.

## The frame

- Opening sets the frame URL lazily. A remembered open side panel assigns it on load.
- **Minimize, Escape and the Chat button collapse**: the frame is kept, so the
  conversation is still there when the launcher restores the panel.
- **Close discards the frame**; reopening loads fresh canonical Chat.
- A kept frame is replaced on reopen when it no longer shows Chat for the page
  under the panel (it left `/chat/`, or the page's path changed).

The header names the page (`pageName(document.title)`: the title's first two
parts without the site name or an environment tag), never just "Chat".

## Parent navigation

Unchanged: `embed-navigation.ts` accepts a navigation request only from the
current iframe window, same origin, with the typed command and an allowed
target. The panel closes and discards its frame before navigating, duplicate
commands coalesce, and `pageshow` releases the guard after Back/Cancel. Loading
Chat does not send a message, run an agent or alter the user's theme preference.

## Tests

```sh
node_modules/.bin/vitest run --configLoader runner tests/ts/shared/components/site-dock-*.test.ts
```

`site-dock-agent-panel-state.test.ts` covers the remembered state, sizes and
page names; `site-dock-chat-panel-navigation.test.ts` drives the real DOM
controller (side panel, sheet, collapse/restore, remembered state, trusted and
rejected navigation) with the navigation callback as the boundary.
