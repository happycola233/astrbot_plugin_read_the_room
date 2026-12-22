"""Geometry for the pictures: points, paths, packed circles, the ring of bonds."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from typing import Any

Point = tuple[float, float]


def polar(cx: float, cy: float, r: float, angle: float) -> Point:
    """A point on a circle; the angle in degrees, clockwise from the top."""
    a = math.radians(angle - 90)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def arc(cx: float, cy: float, r: float, start: float, end: float) -> str:
    """The path of a part of a circle, clockwise between two angles."""
    (x1, y1), (x2, y2) = polar(cx, cy, r, start), polar(cx, cy, r, end)
    return f"M{x1:.2f} {y1:.2f}A{r:.2f} {r:.2f} 0 {int(end - start > 180)} 1 {x2:.2f} {y2:.2f}"


def slant(x: float, y: float, w: float, h: float, lean: float) -> list[Point]:
    """A box whose top is moved to the right by ``lean``."""
    return [(x + lean, y), (x + w + lean, y), (x + w, y + h), (x, y + h)]


def shape(points: Sequence[Point]) -> str:
    """The path of a closed shape with straight sides."""
    return "M" + "L".join(f"{x:.2f} {y:.2f}" for x, y in points) + "Z"


def nestle(radii: Sequence[float], gap: float, wide: float = 1.0) -> list[Point]:
    """Lay circles where they touch two others, as near the middle as possible.

    Args:
        radii: The circles, big ones first; small ones then fill the gaps.
        gap: The room between two circles.
        wide: Over 1 for a group that is broader than high.

    Returns:
        The centre of each circle.
    """
    spots: list[Point] = []

    def cost(x: float, y: float) -> float:
        return (x / wide) ** 2 + (y * wide) ** 2

    for i, r in enumerate(radii):
        if i < 2:
            spots.append((i * (radii[0] + r + gap), 0.0))
            continue
        best: tuple[float, float, float] | None = None
        for a in range(i):
            for b in range(a + 1, i):
                (ax, ay), (bx, by) = spots[a], spots[b]
                ra, rb, d = radii[a] + r + gap, radii[b] + r + gap, math.hypot(bx - ax, by - ay)
                if d > ra + rb or d < abs(ra - rb) or d == 0:
                    continue
                along = (ra * ra - rb * rb + d * d) / (2 * d)
                high = math.sqrt(max(0.0, ra * ra - along * along))
                ux, uy = (bx - ax) / d, (by - ay) / d
                for side in (1, -1):
                    x, y = ax + along * ux - side * high * uy, ay + along * uy + side * high * ux
                    if best is not None and cost(x, y) >= best[0]:
                        continue
                    if all(
                        math.hypot(x - sx, y - sy) >= r + sr + gap - 0.01
                        for (sx, sy), sr in zip(spots, radii, strict=False)
                    ):
                        best = (cost(x, y), x, y)
        assert best is not None  # next to the outermost two there is always room
        spots.append(best[1:])
        if i in (3, 7):
            # Keep the weight in the middle.
            weights = [q * q for q in radii[: i + 1]]
            mx = sum(x * q for (x, _), q in zip(spots, weights, strict=True)) / sum(weights)
            my = sum(y * q for (_, y), q in zip(spots, weights, strict=True)) / sum(weights)
            spots = [(x - mx, y - my) for x, y in spots]
    return spots


def ring(
    bonds: Sequence[dict[str, Any]],
    people: int,
    cx: float,
    cy: float,
    *,
    radius: float,
    picture: float,
    thick: float,
    broadest: float,
    gap: float,
    full: float = 0.86,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """Members around a circle and ribbons between those who have to do with each other.

    The same ring as on the plugin's page, see ``views/panel/graph.js``.

    Args:
        bonds: Pairs with their weight, the closest first.
        people: How many members fit around the circle.
        cx: Middle of the circle.
        cy: Middle of the circle.
        radius: How far out the pictures are.
        picture: How large they are.
        thick: How thick the arcs in front of them are.
        broadest: The breadth of the busiest member's ribbons together.
        gap: The room between a picture and its arc.
        full: The share of the circle the arcs take up.

    Returns:
        The seats with position and arc, the ribbons with path and strength,
        and the radius of the circle inside.
    """
    ties: Counter[str] = Counter()
    for bond in bonds:
        for uid in bond["between"]:
            ties[uid] += bond["weight"]
    chosen = [uid for uid, _ in ties.most_common(people)]
    # The bot sits at the top when it has anything to do with them.
    chosen.sort(key=lambda uid: uid != "")
    shown = [bond for bond in bonds if all(uid in chosen for uid in bond["between"])]
    order = _seat(chosen, shown)
    count = len(order)
    seat = {uid: i for i, uid in enumerate(order)}
    outer = radius - picture / 2 - gap
    inner = outer - thick / 2 - 3

    def at(far: float, a: float) -> str:
        return f"{cx + far * math.cos(a):.1f} {cy + far * math.sin(a):.1f}"

    def along(far: float, a: float, b: float) -> str:
        return f"A{far:.1f} {far:.1f} 0 {int(b - a > math.pi)} 1 {at(far, b)}"

    totals = [sum(bond["weight"] for bond in shown if uid in bond["between"]) for uid in order]
    room = 2 * math.pi * inner * full / count
    unit = min(broadest, room) / max(totals)

    def broad(bond: dict[str, Any]) -> float:
        return max(1.2, bond["weight"] * unit) / inner

    ends: dict[tuple[int, str], tuple[float, float]] = {}
    seats = []
    for position, uid in enumerate(order):
        middle = position * 2 * math.pi / count - math.pi / 2
        mine = []
        for index, bond in enumerate(shown):
            if uid in bond["between"]:
                other = next(one for one in bond["between"] if one != uid)
                mine.append(((seat[other] - position + count) % count, index))
        mine.sort(reverse=True)
        size = sum(broad(shown[index]) for _, index in mine)
        here = middle - size / 2
        for _, index in mine:
            ends[index, uid] = (here, here + broad(shown[index]))
            here += broad(shown[index])
        half, cap = math.pi / count * full, thick / 2 / outer
        spans = ((middle - half + cap, middle + half - cap),)
        spans += ((middle - size / 2 + min(cap, size / 2), middle + size / 2 - min(cap, size / 2)),)
        track, own = (f"M{at(outer, a)}{along(outer, a, max(b, a + 0.001))}" for a, b in spans)
        x, y = cx + radius * math.cos(middle), cy + radius * math.sin(middle)
        seats.append({"uid": uid, "x": x, "y": y, "angle": middle, "track": track, "arc": own})

    def curve(a: float, b: float) -> str:
        """Between neighbours a shallow bend, across the circle a deep one."""
        depth = inner * (1 - 0.96 * abs(math.sin((b - a) / 2)) ** 0.75)
        return f"C{at(depth, a)} {at(depth, b)} {at(inner, b)}"

    ribbons = []
    for index, bond in enumerate(shown):
        (a, b), (c, d) = (ends[index, uid] for uid in bond["between"])
        path = f"M{at(inner, a)}{along(inner, a, b)}{curve(b, c)}{along(inner, c, d)}{curve(d, a)}Z"
        ribbons.append({**bond, "path": path, "strength": math.sqrt(bond["weight"] / shown[0]["weight"])})
    return seats, ribbons, inner


def _seat(uids: list[str], bonds: Sequence[dict[str, Any]]) -> list[str]:
    """An order around the circle with short ribbons and the busy ones spread out."""
    count = len(uids)
    index = {uid: i for i, uid in enumerate(uids)}
    ties = [(index[bond["between"][0]], index[bond["between"][1]], bond["weight"]) for bond in bonds]
    total = [sum(weight for a, b, weight in ties if i in (a, b)) or 1 for i in range(count)]
    busy = [weight / max(total) for weight in total]

    def cost(order: list[int]) -> float:
        at = [0] * count
        for position, one in enumerate(order):
            at[one] = position
        out = 0.0
        for a, b, weight in ties:
            step = abs(at[a] - at[b])
            out += ((1 - busy[a]) / total[a] + (1 - busy[b]) / total[b]) * weight * min(step, count - step)
        for position, one in enumerate(order):
            out += busy[one] * (2 * busy[order[(position + 1) % count]] + busy[order[(position + 2) % count]])
        return out

    order = list(range(count))
    least, better = cost(order), True
    while better:
        better = False
        for i in range(1, count):
            for j in range(i + 1, count):
                order[i], order[j] = order[j], order[i]
                now = cost(order)
                if now < least - 1e-6:
                    least, better = now, True
                else:
                    order[i], order[j] = order[j], order[i]
    return [uids[i] for i in order]
