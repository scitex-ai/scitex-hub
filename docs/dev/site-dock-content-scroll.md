# Phone dock visibility while reading

The shared site dock remains a true fixed overlay. It does not reserve page
height or add leaf-specific padding. On viewports up to 768 pixels wide, an
expanded bottom dock temporarily becomes its existing grip pill when the user
scrolls content outside it. Capture-phase scroll handling includes nested
workspace scrollers, not only document scrolling.

Wheel, touch and scrolling-key intent arm this behavior; a measured change in
scroll position is required. Startup restoration and a scroll event without
movement do not collapse it. Scrolling the dock or its chat panel, a floating
dock, and an already minimized dock are unchanged. Desktop behavior is unchanged.

Tapping the grip or pressing Enter/Space restores the transiently collapsed
dock. Widening to desktop restores it too. Neither automatic collapse nor this
restoration changes localStorage or the saved minimized preference. Explicit
manual minimization continues to use the existing per-device preference.
The existing keyboard-focus avoidance remains in place.

## Reading surfaces (opt-in exception)

A page whose content lives in fixed-height scrollers that end at the viewport
bottom (the Live Paper PDF and claim-evidence sheet) can never scroll its last
lines out from under the pill. Such an app adds `stx-dock-clear-frame` to its
manifest `body_class`. At phone width (up to 768 pixels) that page's
`#main-content` frame then stops above the pill's band (pill height + gap +
`env(safe-area-inset-bottom)`), and while the dock is minimized or floating the
agent launcher sits in that band beside the pill instead of over the page.
Unmarked pages and desktop widths are unchanged. Source:
`static/shared/css/components/site-dock-frame-clearance.css`; contract:
`tests/templates/test_site_dock_frame_clearance.py`.

Live Paper no longer uses the band (2026-12-13): scitex-live-paper 0.5.38 and
later measure the dock and the launcher themselves and pad their scrollers
clear of them on a phone, so the band only cost the paper about 60 pixels.
An app whose scrollers cannot do that can still opt in.

Source: `static/shared/ts/components/site-dock.ts` and
`_site-dock/content-scroll.ts` and `_site-dock/minimize.ts`. DOM regressions are in
`tests/ts/shared/components/site-dock-content-scroll.test.ts`; the existing
`tests/templates/test_site_dock_overlay_contract.py` remains the layout contract.
