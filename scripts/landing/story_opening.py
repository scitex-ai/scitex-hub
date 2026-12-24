"""The two drawings above the labyrinth in the "why-first" story.

``Opening``: an AI brings out many results, and one golden thread holds them.
``Reason``: a number without its data, and one that the thread leads back to them.
They are two drawings, because the film may stand between them. The thread leaves
the first at the right side, enters the second there, and runs on into the
labyrinth, which is the next drawing of the page.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Board:
    name: str
    kind: str
    width: int
    height: int
    thread: float
    reach: int  # how far down the thread may be drawn, beyond the board too
    side: int  # where the thread passes the sections

    @property
    def wide(self):
        return self.kind == "wide"


@dataclass(frozen=True)
class Opening(Board):
    robot: tuple  # x, y, size
    sheets: tuple  # x, width, height, then the middle of each
    top: int  # where the thread begins


@dataclass(frozen=True)
class Reason(Board):
    plain: tuple  # card without data: number, question mark, y
    held: tuple  # card with data: right edge, number, left edge, y
    down: str  # from the second card to the entrance of the labyrinth
    account: tuple  # from the receipt to its line of the account: x, x, y


OPENING_WIDE = Opening(
    name="opening-wide", kind="wide", width=1400, height=500, thread=12, reach=520, side=1374,
    robot=(900, 258, 64), sheets=(1230, 64, 84, (100, 205, 310, 415)), top=36,
)  # fmt: skip
OPENING_PHONE = Opening(
    name="opening-phone", kind="phone", width=390, height=480, thread=6, reach=500, side=382,
    robot=(66, 362, 36), sheets=(300, 34, 44, (302, 362, 422)), top=266,
)  # fmt: skip
REASON_WIDE = Reason(
    name="reason-wide", kind="wide", width=1400, height=616, thread=12, reach=1330, side=1374,
    plain=(505, 205, 478), held=(1300, 1150, 720, 478),
    down="C685 478 685 506 685 536V551C685 631 492 586 492 676V1310",
    account=(890, 1000, 157),
)  # fmt: skip
REASON_PHONE = Reason(
    name="reason-phone", kind="phone", width=390, height=704, thread=6, reach=1200, side=382,
    plain=(262, 84, 480), held=(370, 262, 20, 624),
    down="C8 624 8 634 8 658V1140C8 1166 14 1172 28 1172",
    account=(170, 206, 283),
)  # fmt: skip


def draw_opening(art) -> None:
    lay = art.lay
    x, y, size = lay.robot
    left, w, h, middles = lay.sheets
    line = 3 if lay.wide else 1.8
    start, bend = x + size * 0.75, (left - x) * 0.45
    fan = "".join(
        f"M{start:.0f} {y}C{start + bend:.0f} {y} {left - bend:.0f} {m} {left - line * 3:.0f} {m}"
        for m in middles
    )
    art.path(fan, "s-warp", line)
    art.robot(x, y, size, "s-robot s-robot--big")

    # the thread holds every result
    middle, low, turn = left + w / 2, middles[-1] + h * 0.55, 18 if lay.wide else 14
    art.thread(
        f"M{middle:.0f} {lay.top}V{low:.0f}Q{middle:.0f} {low + turn:.0f} {middle + turn:.0f} {low + turn:.0f}"
        f"H{lay.side - turn}Q{lay.side} {low + turn:.0f} {lay.side} {low + turn * 2:.0f}V{lay.height + 4}",
        "opening",
    )
    for m in middles:
        art.path(f"M{left} {m - h / 2:.0f}h{w}v{h}h{-w}z", "s-lit", line)
        if m == middles[1]:  # checking also finds what does not fit
            mark = f"M{left + w * 0.2:.1f} {m:.1f}h{w * 0.6:.1f}"
            art.path(mark, "s-thread", h * 0.13)
            for q in (-0.26, 0.26):
                art.path(f"M{left + w * 0.2:.1f} {m + h * q:.1f}h{w * 0.6:.1f}", "s-warp", line * 0.9)
            continue
        words = "".join(
            f"M{left + w * 0.2:.1f} {m - h * 0.26 + q * h * 0.16:.1f}h{w * (0.35 if q == 2 else 0.6):.1f}"
            for q in range(3)
        )
        art.path(words, "s-warp", line * 0.9)
        art.path(
            f"M{left + w * 0.5:.1f} {m + h * 0.28:.1f}l{w * 0.13:.1f} {w * 0.13:.1f}l{w * 0.24:.1f} {-w * 0.27:.1f}",
            "s-tick", line * 1.7,
        )  # fmt: skip


def draw_reason(art) -> None:
    lay = art.lay
    first, question, level = lay.plain
    dash = ' stroke-dasharray="2 14"' if lay.wide else ' stroke-dasharray="1 8"'
    art.path(f"M{first} {level}H{question}", "s-warp", 5 if lay.wide else 3, dash)
    edge, number, out, row = lay.held
    turn = 80 if lay.wide else 14
    art.thread(
        f"M{lay.side} -4V{row - turn}Q{lay.side} {row} {edge} {row}H{number}", "reason"
    )
    art.thread(f"M{number} {row}H{out}{lay.down}", "clew")
    receipt, book, line = lay.account
    art.thread(f"M{receipt} {line}H{book}", width=lay.thread * 0.7)


def draw_board(art) -> None:
    (draw_opening if isinstance(art.lay, Opening) else draw_reason)(art)
