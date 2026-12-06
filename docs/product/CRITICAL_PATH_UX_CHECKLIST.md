# Critical path: UX checklist

Status: product rule for every change that touches the onboarding path.
Automated half: `tests/e2e/playwright/test_critical_path.py` (`make critical-path`).
Parent spec: [PRIVATE_BETA_LOGIN_TO_WOW.md](PRIVATE_BETA_LOGIN_TO_WOW.md).

## Rule

An unpolished screen is worse than no screen, because it costs the user effort and trust.
So there is **one** critical path, and it meets the bar below on every change.
Everything off the path that is half-finished is **hidden or clearly de-emphasised**
(feature flag, nav pruning, not linked from the path). It is not polished piecemeal.

Target: first "wow" in under 5 minutes, full tour in about 10 minutes.

## The path

| Id | Screen | URL | The visitor should come away knowing |
|---|---|---|---|
| CP01 | Landing | `/landing/` | What SciTeX does for *them*; the primary button opens the guided demo, free signup (free plan) is second |
| CP02 | Guided demo (read-only, no sign-up) | `/demo/` | What a finished project looks like: data, scripts, a figure, the paper |
| CP02b | Showcase Live Paper (signed out) | `/<owner>/<slug>/live/` | Clicking a number shows its source file, hash and run (CP02c) |
| CP03 | Sign up | `/auth/signup/` | How long it takes and what it costs |
| CP04 | First screen after sign-in | `/` | Where their work lives, and the one button to start |
| CP05 | Create project | `/new/` | Which template to pick (the guided showcase is the default) |
| CP06 | Figures | `/apps/figrecipe/?project=…` | The figure came from code + data in their project |
| CP07 | Statistics | `/apps/stats/?project=…` | The test, its result and its effect size |
| CP08 | Manuscript PDF | `/apps/writer/?project=…` | The paper compiles, with the figure and numbers in it |
| CP09 | Provenance | `/apps/clew/?project=…` | Each claim traces back to the script and data that made it |
| CP10 | Live Paper | `/apps/live-paper/?project=…` | Clicking a number in the paper shows where it came from |
| CP11 | API key | `/accounts/settings/api-keys/` | How to do the same with their own data or agent |

The guided demo shows the PUBLIC project named by `SCITEX_HUB_SHOWCASE_PROJECT`
(default `ywatanabe/example-project-mnist`) through the read-only Live Paper at
`/<owner>/<slug>/live/`. Nothing runs: there is no visitor or guest execution
identity. Its project's visibility is the only access rule (a private project is
the same 404 as a missing one), and every write or re-verify endpoint is refused
for everyone on that route. Without a public showcase that has a Live Paper
bundle, `/demo/` sends the visitor to the demo videos (`/demos/`).

## The bar (every step, desktop 1920x1080 and iPhone 14 390x844)

Automated (failing any of these fails `test_critical_path.py`):

- [ ] HTTP < 400 and the shell finishes hydrating.
- [ ] No uncaught JavaScript exception.
- [ ] Real content is visible (not just header and footer).
- [ ] No dead-end wording on screen: "not available yet", "coming soon",
      "Server Error", "Page not found", "Something went wrong", a traceback, "TODO", "WIP".
- [ ] Mobile: no sideways scrolling.
- [ ] Desktop: the first Tab press lands on a visible control.
- [ ] Every same-origin link a user can see on the page answers HTTP < 400.

By eye, on the screenshots in `GITIGNORED/e2e_screenshots/critical-path/`:

- [ ] One primary action per screen, and it is the next step on the path.
- [ ] Typography and spacing match the shared tokens (no stray fonts, sizes or colours).
- [ ] Copy says what the user gets, in their words. No internal names (hosts, paths, package ids).
- [ ] Loading, empty, error and success states each say what is happening and what to do next.
- [ ] Nothing on the screen leads off the path to an unfinished feature.
- [ ] Numbers shown (prices, limits, times) agree with every other screen.

## How to run

```bash
# Against a local hub
make critical-path SCITEX_BASE_URL=http://127.0.0.1:8000

# Against the dev server through the SSH tunnel, inside a real project
make critical-path SCITEX_BASE_URL=http://127.0.0.1:18011 SCITEX_E2E_PROJECT=<owner>/<slug>

# The read-only viewer over plain HTTP (public vs private, no writes)
SCITEX_BASE_URL=http://127.0.0.1:18011 SCITEX_E2E_PRIVATE_PROJECT=<owner>/<private-slug> \
  python -m pytest tests/e2e/test_07_public_readonly_viewer.py -o addopts=
```

`SCITEX_E2E_SHOWCASE_PROJECT` overrides the showcase both tests walk.

Signed-in steps use the synthetic E2E account (`SCITEX_E2E_TEST_USER`, `SCITEX_E2E_TEST_PASS`).
Never run it with a real person's account: the screenshots are shareable artefacts.

## When you change the path

1. Run `make critical-path` before and after the change; attach the screenshots of the
   steps you touched to the pull request.
2. If a step is red for a reason outside your change, say so in the pull request and link
   the card. Do not weaken the check.
3. Adding a step: add it to `STEPS` in the test and to the table above, with the same id.
