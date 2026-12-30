"""The labyrinth of the first page: its walls, its one way and its dead ends."""

from __future__ import annotations

import math

from story_layouts import Layout


def _n(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".") if value % 1 else str(int(value))


def _p(point) -> str:
    return f"{_n(point[0])} {_n(point[1])}"


class Labyrinth:
    """A round maze in which exactly one way leads to every place."""

    def __init__(self, layout: Layout, seed: int):
        self.lay, state = layout, seed
        rings = range(layout.rings)
        self.count = [8]
        for r in rings[1:]:
            before = self.count[-1]
            wide = 2 * math.pi * (layout.inner + r * layout.ring) / before
            self.count.append(before * (2 if wide > layout.ring * 2 else 1))
        self.open, self.before = set(), {}
        seen, stack = {(0, 0)}, [(0, 0)]
        while stack:
            here = stack[-1]
            free = [cell for cell in self._near(*here) if cell not in seen]
            if not free:
                stack.pop()
                continue
            state = state * 48271 % 2147483647
            there = free[int(state / 2147483647 * len(free))]
            self.open |= {(here, there), (there, here)}
            self.before[there] = here
            seen.add(there)
            stack.append(there)
        last = layout.rings - 1
        self.out = int(layout.gate_at / 2 * self.count[last])
        self.way = [(last, self.out)]
        while self.way[-1] in self.before:
            self.way.append(self.before[self.way[-1]])

    def _near(self, r, i):
        count = self.count
        yield r, (i + 1) % count[r]
        yield r, (i - 1) % count[r]
        if r:
            yield r - 1, i * count[r - 1] // count[r]
        if r < self.lay.rings - 1:
            many = count[r + 1] // count[r]
            for q in range(many):
                yield r + 1, i * many + q

    def score(self, length: int) -> int:
        turns = sum(a[0] != b[0] for a, b in zip(self.way, self.way[1:], strict=False))
        return abs(len(self.way) - length) + abs(turns - 13)

    def at(self, radius, angle):
        x, y = self.lay.centre
        return x + radius * math.cos(angle), y + radius * math.sin(angle)

    def middle(self, r, i):
        return self.lay.inner + (r + 0.5) * self.lay.ring, 2 * math.pi * (i + 0.5) / self.count[r]

    def walls(self) -> str:
        d, lay = [], self.lay
        arc = lambda radius, a, b: (  # noqa: E731
            f"M{_p(self.at(radius, a))}A{_n(radius)} {_n(radius)} 0 0 1 {_p(self.at(radius, b))}"
        )
        for r in range(lay.rings):
            near, far = lay.inner + r * lay.ring, lay.inner + (r + 1) * lay.ring
            for i in range(self.count[r]):
                a, b = (2 * math.pi * k / self.count[r] for k in (i, i + 1))
                inward = (
                    ((r, i), (r - 1, i * self.count[r - 1] // self.count[r])) in self.open
                    if r
                    else i == 0
                )
                if not inward:
                    d.append(arc(near, a, b))
                if ((r, i), (r, (i + 1) % self.count[r])) not in self.open:
                    d.append(f"M{_p(self.at(near, b))}L{_p(self.at(far, b))}")
                if r == lay.rings - 1 and i != self.out:
                    d.append(arc(far, a, b))
        return "".join(d)

    def path(self):
        """Points from the middle to the gate."""
        lay = self.lay
        cells = [self.middle(*cell) for cell in reversed(self.way)]
        points = [self.at(0, 0), self.at(lay.inner * 0.9, cells[0][1]), self.at(*cells[0])]
        for (r0, a0), (r1, a1) in zip(cells, cells[1:], strict=False):
            while a1 - a0 > math.pi:
                a1 -= 2 * math.pi
            while a0 - a1 > math.pi:
                a1 += 2 * math.pi
            points += [
                self.at(r0 + (r1 - r0) * u / 4, a0 + (a1 - a0) * u / 4) for u in range(1, 5)
            ]
        angle = 2 * math.pi * (self.out + 0.5) / self.count[-1]
        return [*points, self.at(lay.inner + lay.rings * lay.ring + lay.wall * 2, angle)]

    def dead_ends(self):
        for r in range(1, self.lay.rings):
            for i in range(self.count[r]):
                ways = sum(a == (r, i) for a, _b in self.open)
                if ways == 1 and (r, i) not in self.way:
                    yield self.at(*self.middle(r, i))


def best_seed(layout: Layout, length: int) -> int:
    return min(range(1, 900), key=lambda seed: Labyrinth(layout, seed).score(length))
