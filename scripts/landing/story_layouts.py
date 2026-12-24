"""Where everything stands in the story of the first page, in its two layouts.

The places of the cards are the places that ``landing-story.css`` gives them:
change both together.
"""

from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self):
        return self.x + self.w

    @property
    def bottom(self):
        return self.y + self.h

    @property
    def cx(self):
        return self.x + self.w / 2

    @property
    def cy(self):
        return self.y + self.h / 2


@dataclass(frozen=True)
class Layout:
    name: str
    width: int
    height: int
    thread: float
    # the labyrinth
    centre: tuple
    inner: float
    ring: float
    rings: int
    wall: float
    gate_at: float  # the way in, as a part of pi
    seed: int
    entrance: tuple  # the source data: the thread is tied here
    ball: float  # its radius: it lies in the middle and holds the number
    knee: tuple  # where the thread bends before the gate
    # cards of the second part, and the number in the paper
    data: Box
    source: tuple  # the marked cell, where the thread starts
    calc: Box
    plot: Box
    paper: Box
    number: tuple
    arrows: tuple  # (x from, x to, y) of the two directions
    screen: Box
    screen_in: float
    screen_out: float
    # the cloth
    cloth: tuple  # left, right, top
    pitch: float
    weft: float
    per_tool: int
    # the end
    sheets: tuple  # x, y, columns, rows, width, height, gap
    lit: Box
    root: tuple
    questions: tuple
    question: float
    kind: str = ""  # "wide" or "phone", when the name says more
    end_ball: tuple = ()  # the thread ends in this ball instead of the questions

    @property
    def wide(self):
        return (self.kind or self.name) == "wide"


WIDE = Layout(
    name="wide", width=1400, height=3895, thread=12,
    centre=(975, 456), inner=123, ring=39, rings=7, wall=8, gate_at=0.84, seed=116,
    entrance=(492, 740), ball=110, knee=(56, 44),
    data=Box(90, 1129, 512, 126), source=(578, 1209),
    calc=Box(740, 1141, 234, 105), plot=Box(1090, 955, 240, 166),
    paper=Box(910, 1273, 420, 110), number=(1200, 1376),
    arrows=((812, 1040, 983), (570, 90, 1476)),
    screen=Box(150, 1739, 1080, 638), screen_in=0.08, screen_out=0.74,
    cloth=(70, 1330, 2689), pitch=24, weft=15, per_tool=2,
    sheets=(74, 3316, 7, 3, 56, 76, 16), lit=Box(660, 3292, 200, 264),
    root=(1120, 3590), questions=((1000, 3356), (1080, 3296), (1190, 3296), (1280, 3356)),
    question=33,
)  # fmt: skip

PHONE = Layout(
    name="phone", width=390, height=3580, thread=6,
    centre=(195, 408), inner=62, ring=16.5, rings=6, wall=3.5, gate_at=0.72, seed=122,
    entrance=(72, 606), ball=56, knee=(16, 20),
    data=Box(20, 1000, 286, 82), source=(275, 1082),
    calc=Box(20, 1160, 178, 74), plot=Box(216, 1140, 154, 108),
    paper=Box(20, 1320, 350, 74), number=(217, 1390),
    arrows=((296, 368, 948), (206, 22, 1442)),
    screen=Box(20, 1798, 334, 386), screen_in=0.09, screen_out=0.79,
    cloth=(22, 368, 2432), pitch=13, weft=8, per_tool=4,
    sheets=(22, 2948, 6, 3, 24, 32, 7), lit=Box(236, 2932, 92, 122),
    root=(195, 3290), questions=((70, 3192), (150, 3156), (240, 3156), (320, 3192)),
    question=20,
)  # fmt: skip


def _lower(box: Box, by: int) -> Box:
    return replace(box, y=box.y + by)


def why_first(layout: Layout, gap: int, strip: int, height: int, end_ball: tuple) -> Layout:
    """The same drawing for the "why-first" story: room for the two boxes above the
    real screen (gap) and for a second screen under it (strip), and at the end the thread lies in a ball beside the buttons."""
    left, right, top = layout.cloth
    return replace(
        layout,
        name=f"why-{layout.name}",
        kind=layout.name,
        height=height,
        screen=_lower(layout.screen, gap),
        cloth=(left, right, top + gap + strip),
        end_ball=end_ball,
    )


WHY_WIDE = why_first(WIDE, gap=230, strip=330, height=4400, end_ball=(640, 4166, 92))
WHY_PHONE = why_first(PHONE, gap=250, strip=216, height=4028, end_ball=(336, 3710, 27))
