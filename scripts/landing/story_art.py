#!/usr/bin/env python3
"""Draw the pictures of the first page's story: one golden thread, in two layouts.

The page tells one story while one scrolls: the labyrinth, the way forward and
back, the cloth, the next questions. The words stand in the template
(``landing_story.html``). The pictures behind them are drawn here and kept in the
repository, so the page needs neither JavaScript nor time to draw them::

    python scripts/landing/story_art.py          # write both files
    python scripts/landing/story_art.py --check  # do they match this script?
"""

from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

from story_labyrinth import Labyrinth, _n, _p, best_seed
from story_layouts import PHONE, WHY_PHONE, WHY_WIDE, WIDE, Layout
from story_opening import (
    OPENING_PHONE,
    OPENING_WIDE,
    REASON_PHONE,
    REASON_WIDE,
    Board,
    draw_board,
)

OUT = (
    Path(__file__).resolve().parents[2]
    / "apps/infra/public_app/templates/public_app/landing_partials/story"
)


TOOLS = 4


def _soft(points) -> str:
    d = [f"M{_p(points[0])}"]
    for here, there in zip(points[1:], points[2:], strict=False):
        middle = ((here[0] + there[0]) / 2, (here[1] + there[1]) / 2)
        d.append(f"Q{_p(here)} {_p(middle)}")
    return "".join(d) + f"L{_p(points[-1])}"


DRAWINGS = (
    WIDE,
    PHONE,
    WHY_WIDE,
    WHY_PHONE,
    OPENING_WIDE,
    OPENING_PHONE,
    REASON_WIDE,
    REASON_PHONE,
)


LOOSE_END = (
    '<path stroke-width="20" fill="none" d="M352 352C410 346 440 367 440 397'
    'C440 420 425 442 404 441C390 440 380 429 384 418C387 408 400 406 407 414"/>'
)


class Art:
    def __init__(self, layout: Layout):
        self.lay, self.parts, self.defs = layout, [], []

    def add(self, markup: str):
        self.parts.append(markup)

    def path(self, d: str, name: str, width: float, extra: str = ""):
        self.add(f'<path class="{name}" stroke-width="{_n(width)}"{extra} d="{d}"/>')

    def thread(self, d: str, name: str = "", width: float | None = None):
        """An edge, the thread and its twist. A named one can be drawn by a mask."""
        width = width or self.lay.thread
        twist = f"{_n(width * 0.9)} {_n(width * 1.1)}"
        body = (
            f'<path class="s-edge" stroke-width="{_n(width + 5)}" d="{d}"/>'
            f'<path class="s-thread" stroke-width="{_n(width)}" d="{d}"/>'
            f'<path class="s-twist" stroke-width="{_n(width * 0.32)}" stroke-dasharray="{twist}" d="{d}"/>'
        )
        if not name:
            self.add(f"<g>{body}</g>")
            return
        mask = f"story-{self.lay.name}-{name}"
        steps = "".join(
            f'<path pathLength="1" d="M{part}"/>' for part in d.split("M") if part
        )
        self.defs.append(
            f'<mask id="{mask}" class="s-mask" maskUnits="userSpaceOnUse" x="-50" y="-10"'
            f' width="{self.lay.width + 100}" height="{getattr(self.lay, "reach", self.lay.height)}"'
            f' stroke-width="{_n(self.lay.thread * 2 + 4)}">{steps}</mask>'
        )
        self.add(f'<g mask="url(#{mask})" data-story-thread="{name}">{body}</g>')

    def robot(self, x, y, size, name="s-robot"):
        self.add(
            f'<g class="{name}" transform="translate({_p((x, y))}) scale({_n(size / 24)})">'
            '<path d="M-1-13h2v4h-1v1h7a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3h-14a3 3 0 0 1-3-3v-9a3 3 0 0 1 3-3h5v-1z'
            'M-13-2h2v6h-2zM11-2h2v6h-2z"/>'
            '<path class="s-face" d="M-6-4h4v4h-4zM2-4h4v4h-4zM-6 3h3v2h-3zM-1.500 3h3v2h-3zM3 3h3v2h-3z"/></g>'
        )

    def person(self, x, y, size, name="s-person"):
        self.add(
            f'<path class="{name}" transform="translate({_p((x, y))}) scale({_n(size / 24)})"'
            ' d="M0-12a6 6 0 0 1 0 12a6 6 0 0 1 0-12zM-10 12v-2a7 7 0 0 1 7-7h6a7 7 0 0 1 7 7v2z"/>'
        )

    def ball(self, place, name="ball", loose=True):
        x, y, r = place
        clip = f"story-{self.lay.name}-{name}"
        self.defs.append(f'<clipPath id="{clip}"><circle cx="244" cy="246" r="146"/></clipPath>')
        self.add(
            f'<g class="s-ball" transform="translate({_p((x, y))}) scale({r / 148:.4f}) translate(-244 -246)">'
            '<circle cx="244" cy="246" r="148" stroke-width="20"/>'
            f'<path clip-path="url(#{clip})" stroke-width="17" d="M92 184C155 137 250 133 382 186M88 251C160 197 254 193 402 262'
            "M99 325C184 267 285 281 396 339M142 381C200 336 294 324 357 369M163 88C127 183 165 316 239 401"
            'M245 92C210 182 244 313 321 395M320 125C286 219 310 303 378 343"/>'
            + (LOOSE_END if loose else "")
            + "</g>"
        )


def _labyrinth(art: Art):
    lay = art.lay
    maze = Labyrinth(lay, lay.seed)
    art.path(maze.walls(), "s-warp", lay.wall)
    points = maze.path()
    gate = points[-1]
    # tied at the entrance, where the source data are, and laid on the way in
    start = [lay.entrance, (gate[0] - lay.knee[0], gate[1] + lay.knee[1])]
    art.thread(_soft([*start, *reversed(points)]), "laid")
    art.ball((*lay.centre, lay.ball), loose=False)
    dead = list(maze.dead_ends())
    step = math.ceil(len(dead) / 7)
    for place in dead[1::step]:
        art.robot(*place, 28 if lay.wide else 16)


def _forward_and_back(art: Art):
    lay, wide = art.lay, art.lay.wide
    head = 15 if wide else 8
    for x0, x1, y in lay.arrows:
        s = 1 if x1 > x0 else -1
        back = x1 - s * head * 1.3
        d = f"M{x0} {y}H{x1}M{_n(back)} {y - head}L{x1} {y}L{_n(back)} {y + head}"
        art.path(d, "s-arrow", 6 if wide else 3)
    d, c, f, a, n = lay.data, lay.calc, lay.plot, lay.paper, lay.number
    x, y = lay.entrance
    if wide:
        down = f"M{x} {y}C{x} 905 28 860 28 1015S24 {_n(d.cy)} {d.x} {_n(d.cy)}"
        sx, sy = lay.source
        steps = (
            f"M{sx} {sy}C{sx + 60} {sy + 60} {c.x - 60} {_n(c.cy - 40)} {c.x} {_n(c.cy)}"
            f"M{c.right} {_n(c.cy)}C{c.right + 70} {_n(c.cy)} {a.x + 120} {_n(c.cy - 10)} {a.x + 130} {a.y}"
        )
        branch = f"M{c.right} {_n(c.cy)}C{c.right + 70} {_n(c.cy)} {f.x - 70} {f.cy} {f.x} {f.cy}"
    else:
        down = f"M{x - 44} {y}C8 {y} 8 {y + 10} 8 {y + 34}V930C8 1010 {d.x - 14} {d.cy} {d.x} {d.cy}"
        sx = lay.source[0]
        steps = (
            f"M{sx} {d.bottom}C{sx} {d.bottom + 34} {c.cx} {d.bottom + 10} {c.cx} {c.y}"
            f"M{c.cx} {c.bottom}C{c.cx} {c.bottom + 40} {n[0]} {c.bottom + 10} {n[0]} {a.y}"
        )
        branch = f"M{c.right} {c.cy}H{f.x}"
    art.thread(down, "down")
    art.thread(steps, "forward")
    # what runs back along the same steps when the number is checked
    back = "".join(
        f'<path pathLength="1" d="M{part}"/>' for part in reversed([p for p in steps.split("M") if p])
    )
    art.add(f'<g class="s-back" stroke-width="{_n(lay.thread * 1.4)}" data-story-back>{back}</g>')
    art.thread(branch, "branch", lay.thread * 0.55)


def _cloth(art: Art):
    lay, wide = art.lay, art.lay.wide
    left, right, top = lay.cloth
    columns = int((right - left) // lay.pitch)
    xs = [left + i * (right - left) / columns for i in range(columns + 1)]
    rows = TOOLS * (lay.per_tool + 1) + 1
    y = lambda j: top + j * lay.pitch  # noqa: E731
    thin, end = lay.weft * 0.62, y(rows + 2.6)
    warp = []
    for i, x in enumerate(xs):
        loose = (18 if wide else 16) + (i * 37 % 29) * (0.7 if wide else 0.6)
        warp.append(
            f"M{_n(x)} {_n(top - lay.pitch * 1.2)}V{_n(end - 20)}"
            f"q{(i % 3 - 1) * 6} 20 {(i % 5 - 2) * 2} {_n(max(6, loose))}"
        )
    art.path("".join(warp), "s-warp", thin)

    def pick(j, colour, first, last):
        low, high = min(first, last), max(first, last)
        line = f"M{_n(xs[first])} {_n(y(j))}H{_n(xs[last])}"
        over = "".join(
            f"M{_n(x)} {_n(y(j) - lay.pitch / 2)}v{_n(lay.pitch)}"
            for i, x in enumerate(xs)
            if low < i < high and (i + j) % 2 == 0
        )
        art.add('<g data-story-pick>')
        art.path(line, "s-edge", lay.weft + (4 if wide else 2))
        art.path(line, colour, lay.weft)
        if colour == "s-thread":
            dash = f' stroke-dasharray="{_n(lay.weft * 0.8)} {_n(lay.weft)}"'
            art.path(line, "s-twist", lay.weft * 0.3, dash)
        art.path(over, "s-edge", thin + 3)
        art.path(over, "s-warp", thin)
        art.add("</g>")

    gold = []
    for j in range(rows - 1):
        clew = j % (lay.per_tool + 1) == lay.per_tool
        if clew:
            gold.append(j)
        pick(j, "s-thread" if clew else ("s-weft2" if j % 2 else "s-weft"), 0, columns)
    human, robot = round(columns * 0.62), round(columns * 0.34)
    pick(rows - 1, "s-weft", 0, human)
    pick(rows, "s-weft2", columns, robot)
    turns, bow = [], 44 if wide else 17
    for i, (j, k) in enumerate(zip(gold, gold[1:], strict=False)):
        x = right if i % 2 else left
        out = x + (bow if i % 2 else -bow)
        turns.append(f"M{x} {_n(y(j))}C{out} {_n(y(j))} {out} {_n(y(k))} {x} {_n(y(k))}")
    art.add("<g data-story-turns>")
    art.thread("".join(turns), width=12 if wide else 7)
    art.add("</g>")
    rx, ry = (66, 26) if wide else (36, 16)
    size = 28 if wide else 17
    for x, j, who in ((xs[robot], rows, "robot"), (xs[human], rows - 1, "person")):
        art.add(f'<g data-story-shuttle="{who}"><ellipse class="s-shuttle s-shuttle--{who}" cx="{_n(x)}" cy="{_n(y(j))}" rx="{rx}" ry="{ry}"/>')
        getattr(art, who)(x, y(j), size, f"s-on-shuttle s-on-shuttle--{who}")
        art.add("</g>")

    # from the number in the paper through the real screen into the cloth
    side = 1374 if wide else 382
    n, s, bend = lay.number, lay.screen, 70 if wide else 26
    enter, leave = s.y + s.h * lay.screen_in, s.y + s.h * lay.screen_out
    first = y(gold[0])
    if wide:
        into = f"M{n[0]} {n[1]}C{n[0] + 20} {n[1] + 50} {side} {n[1] + 6} {side} {n[1] + 90}"
    else:
        into = f"M{n[0]} {n[1]}C{n[0] + 4} {n[1] + 34} {side} {n[1] + 2} {side} {n[1] + 56}"
    into += (
        f"V{_n(enter - bend)}Q{side} {_n(enter)} {s.right} {_n(enter)}"
        f"M{s.right} {_n(leave)}Q{side} {_n(leave)} {side} {_n(leave + bend)}"
        f"V{_n(top - 50)}C{side} {_n(first - 20)} {side + 5} {_n(first)} {right} {_n(first)}"
    )
    art.thread(into, "into")
    return y(gold[-1])


def _next_questions(art: Art, last: float):
    lay, wide = art.lay, art.lay.wide
    x0, y0, columns, rows, w, h, gap = lay.sheets
    line = 2.5 if wide else 1.5
    paper, words, ticks = [], [], []
    for i in range(columns):
        for j in range(rows):
            x, y = x0 + i * (w + gap), y0 + j * (h + gap)
            paper.append(f"M{x} {y}h{w}v{h}h{-w}z")
            words += [
                f"M{_n(x + w * 0.18)} {_n(y + h * (0.2 + q * 0.13))}h{_n(w * (0.37 if q == 3 else 0.64))}"
                for q in range(4)
            ]
            ticks.append(
                f"M{_n(x + w * 0.54)} {_n(y + h * 0.8)}l{_n(w * 0.1)} {_n(w * 0.11)}l{_n(w * 0.2)} {_n(-w * 0.23)}"
            )
    art.add('<g class="s-same">')
    art.path("".join(paper), "s-sheet", line)
    art.path("".join(words), "s-warp", line)
    art.path("".join(ticks), "s-tick", line * 1.8)
    art.add("</g>")

    m, root, side = lay.lit, lay.root, 1374 if wide else 382
    top = m.y - (152 if wide else 82)
    if wide:
        out = (
            f"M{lay.cloth[1]} {_n(last)}C{side} {_n(last)} {side} {_n(last + 40)} {side} {_n(last + 80)}"
            f"V{top - 40}C{side} {top + 70} {m.x + 100} {top} {m.x + 100} {m.y}"
            f"M{m.right} {m.y + 70}C{m.right + 130} {m.y + 70} {m.right + 60} {root[1] + 90} {m.right + 160} {root[1] + 90}"
            f"S{root[0]} {root[1] + 90} {root[0]} {root[1]}"
        )
    else:
        out = (
            f"M{lay.cloth[1]} {_n(last)}C{side} {_n(last)} {side} {_n(last + 30)} {side} {_n(last + 60)}"
            f"V{top + 30}C{side} {top + 62} {m.x + 50} {top + 40} {m.x + 46} {m.y}"
            f"M{m.right} {m.y + 40}C{m.right + 40} {m.y + 40} 380 {m.y + 50} 380 {m.y + 100}"
            f"V{root[1] - 30}C380 {root[1] + 50} {root[0]} {root[1] + 50} {root[0]} {root[1]}"
        )
    art.thread(out, "out")
    art.path(f"M{m.x} {m.y}h{m.w}v{m.h}h{-m.w}z", "s-lit", 7 if wide else 4)
    lines = "".join(
        f"M{_n(m.x + m.w * 0.18)} {_n(m.y + m.h * q)}h{_n(m.w * part)}"
        for q, part in ((0.2, 0.64), (0.34, 0.64), (0.76, 0.42))
    )
    art.path(lines, "s-warp", 4 if wide else 2)
    changed = f"M{_n(m.x + m.w * 0.18)} {_n(m.y + m.h * 0.55)}h{_n(m.w * 0.64)}"
    art.path(changed, "s-thread", 22 if wide else 10)
    art.person(m.right + (6 if wide else 14), m.bottom - (46 if wide else 22), 96 if wide else 46)
    reach, low = (130, 150) if wide else (50, 66)
    for x, y in lay.questions:
        r = lay.question
        art.thread(
            f"M{root[0]} {root[1]}C{root[0]} {root[1] - reach} {x} {y + low} {x} {_n(y + r)}",
            width=lay.thread * 0.6,
        )
        art.add(
            f'<circle class="s-lit" stroke-width="{5 if wide else 3}" cx="{x}" cy="{y}" r="{r}"/>'
            f'<text class="s-ask" x="{x}" y="{_n(y + r * 0.37)}" font-size="{_n(r * 1.05)}">?</text>'
        )


def _ball_again(art: Art, last: float):
    """The thread goes down beside the last sections and lies there as a ball."""
    lay, side = art.lay, 1374 if art.lay.wide else 382
    x, y, r = lay.end_ball
    bend = 70 if lay.wide else 26
    d = f"M{lay.cloth[1]} {_n(last)}C{side} {_n(last)} {side} {_n(last + bend / 2)} {side} {_n(last + bend)}"
    level = y - r - (46 if lay.wide else 16)
    d += (
        f"V{_n(level - bend)}Q{side} {_n(level)} {side - bend} {_n(level)}"
        f"H{_n(min(x + r + bend, side - bend))}Q{_n(x + r * 0.2)} {_n(level)} {_n(x + r * 0.2)} {_n(y - r * 0.9)}"
    )
    art.thread(d, "out")
    art.ball(lay.end_ball, "last-ball")


def draw(layout) -> str:
    art = Art(layout)
    if isinstance(layout, Board):
        draw_board(art)
    else:
        _forward_and_back(art)
        _labyrinth(art)
        last = _cloth(art)
        (_ball_again if layout.end_ball else _next_questions)(art, last)
    body = re.sub(r"(?<=[ ,MLHVCSQAlhvcsqa-])0\.(?=\d)", ".", "".join(art.parts))
    return (
        "{# Drawn by scripts/landing/story_art.py: change that, not this. #}\n"
        f'<svg class="story__art story__art--{"wide" if layout.wide else "phone"}" viewBox="0 0 {layout.width} {layout.height}"'
        ' aria-hidden="true" focusable="false">'
        f"<defs>{''.join(art.defs)}</defs>{body}</svg>\n"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only compare")
    parser.add_argument("--seeds", action="store_true", help="look for a good labyrinth")
    options = parser.parse_args()
    if options.seeds:
        print(best_seed(WIDE, 38), best_seed(PHONE, 30))
        return 0
    stale = 0
    for layout in DRAWINGS:
        target, markup = OUT / f"art_{layout.name.replace('-', '_')}.html", draw(layout)
        if options.check:
            stale += not target.exists() or target.read_text("utf-8") != markup
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(markup, "utf-8")
            print(target.name, len(markup))
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
