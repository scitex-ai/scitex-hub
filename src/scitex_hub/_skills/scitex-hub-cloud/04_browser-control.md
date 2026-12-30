---
description: Drive UI interactions in the user's browser with ui_action().
---

# Browser Control

## ui_action

Drives browser UI actions programmatically: navigation, highlight, click, fill, scroll, etc.

```python
ui_action(steps: list, delay_ms: int = 900, **kw) -> dict
```

**Parameters**

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `steps` | `list` | required | List of action step dicts. Each dict describes one browser action. |
| `delay_ms` | `int` | `900` | Milliseconds to wait between steps. |
| `**kw` | any | — | Forwarded to `CloudClient.__init__`. |

**Returns:** `dict` — result summary from `scitex_cloud`.

**Implementation:** `_Client(**kw).ui_action(steps, delay_ms)`

### Step Format

Each step is a dict. The exact keys are defined by `scitex_cloud`. Common action types include `navigate`, `click`, `fill`, `scroll`, and `highlight`.

- `highlight`, `scroll` and `open-file` run at once. `navigate` opens pages of the Hub only and ends the steps.
- `click` and `fill` ask the user in the page, each time. A no, or no answer within a minute, ends the steps.
- Fields for passwords, codes, payments and typed confirmations are never filled, and the buttons beside them never pressed.
- The result says how many steps were sent, not whether they were done.

### Examples

```python
import scitex as stx

# Single click
stx.cloud.ui_action([
    {"action": "click", "selector": "#submit-btn"}
])

# Multi-step: fill a form, then press its button
stx.cloud.ui_action([
    {"action": "fill", "selector": "#search-input", "value": "my query"},
    {"action": "click", "selector": "#search-btn"},
], delay_ms=500)

# With custom delay between steps
stx.cloud.ui_action(
    steps=[
        {"action": "scroll", "selector": "#results", "direction": "down"},
    ],
    delay_ms=200,
)
```

---

## Notes

- Requires an active browser connection managed by `scitex-cloud`.
- `**kw` passes authentication or connection options to `CloudClient` — see `scitex-cloud` docs for supported kwargs.
- Raises `ImportError` if `scitex-cloud` is not installed (see [01_availability.md](01_availability.md)).
