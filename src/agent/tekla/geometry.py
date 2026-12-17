"""Small dependency-free 3D/2D geometry helpers (units: mm).

Everything in the Tekla pipeline is expressed in global model coordinates:
X = grid numbers (1, 2, 3 ...), Y = grid letters (A, B, C ...), Z = up.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Sequence

EPS = 1e-9


@dataclass(frozen=True)
class Vec3:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0

    def __add__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x + other.x, self.y + other.y, self.z + other.z)

    def __sub__(self, other: "Vec3") -> "Vec3":
        return Vec3(self.x - other.x, self.y - other.y, self.z - other.z)

    def __mul__(self, k: float) -> "Vec3":
        return Vec3(self.x * k, self.y * k, self.z * k)

    __rmul__ = __mul__

    def __neg__(self) -> "Vec3":
        return Vec3(-self.x, -self.y, -self.z)

    def dot(self, other: "Vec3") -> float:
        return self.x * other.x + self.y * other.y + self.z * other.z

    def cross(self, other: "Vec3") -> "Vec3":
        return Vec3(
            self.y * other.z - self.z * other.y,
            self.z * other.x - self.x * other.z,
            self.x * other.y - self.y * other.x,
        )

    def length(self) -> float:
        return math.sqrt(self.dot(self))

    def unit(self) -> "Vec3":
        n = self.length()
        if n < EPS:
            raise ValueError("zero-length vector")
        return self * (1.0 / n)

    def tuple(self, digits: int | None = None) -> tuple[float, float, float]:
        if digits is None:
            return (self.x, self.y, self.z)
        return (round(self.x, digits), round(self.y, digits), round(self.z, digits))

    def __iter__(self):
        yield self.x
        yield self.y
        yield self.z


X = Vec3(1, 0, 0)
Y = Vec3(0, 1, 0)
Z = Vec3(0, 0, 1)
ORIGIN = Vec3(0, 0, 0)


def lerp(a: Vec3, b: Vec3, t: float) -> Vec3:
    return a + (b - a) * t


@dataclass(frozen=True)
class Frame:
    """Right-handed local frame: point = origin + ex*u + ey*v + ez*w."""

    origin: Vec3
    ex: Vec3
    ey: Vec3
    ez: Vec3

    @staticmethod
    def from_xy(origin: Vec3, ex: Vec3, ey_hint: Vec3) -> "Frame":
        ex = ex.unit()
        ez = ex.cross(ey_hint).unit()
        ey = ez.cross(ex).unit()
        return Frame(origin, ex, ey, ez)

    def to_global(self, u: float, v: float, w: float = 0.0) -> Vec3:
        return self.origin + self.ex * u + self.ey * v + self.ez * w

    def p2(self, uv: tuple[float, float], w: float = 0.0) -> Vec3:
        return self.to_global(uv[0], uv[1], w)

    def to_local(self, p: Vec3) -> tuple[float, float, float]:
        d = p - self.origin
        return (d.dot(self.ex), d.dot(self.ey), d.dot(self.ez))

    def offset(self, w: float) -> "Frame":
        return Frame(self.origin + self.ez * w, self.ex, self.ey, self.ez)


def member_frame(start: Vec3, end: Vec3, up: Vec3) -> Frame:
    """Frame of a linear member: ex along the axis, ey = depth (up), ez = width."""
    d = (end - start).unit()
    u = up - d * up.dot(d)
    return Frame(start, d, u.unit(), d.cross(u.unit()).unit())


# ---------------------------------------------------------------- 2D helpers
Point2 = tuple[float, float]


def cross2(o: Point2, a: Point2, b: Point2) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def convex_hull(points: Iterable[Point2]) -> list[Point2]:
    """Andrew's monotone chain; returns counter-clockwise hull without repeats."""
    pts = sorted({(round(p[0], 4), round(p[1], 4)) for p in points})
    if len(pts) <= 2:
        return pts
    lower: list[Point2] = []
    for p in pts:
        while len(lower) >= 2 and cross2(lower[-2], lower[-1], p) <= 1e-7:
            lower.pop()
        lower.append(p)
    upper: list[Point2] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross2(upper[-2], upper[-1], p) <= 1e-7:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def tidy_convex(points: Iterable[Point2], min_edge: float = 2.0) -> list[Point2]:
    """Convex hull without slivers: drops vertices closer than ``min_edge`` to their successor.

    Rounding a clipped polygon to whole millimetres can leave tiny reflex corners; the
    result here is always convex (removing a vertex of a convex polygon keeps it convex).
    """
    poly = convex_hull(points)
    changed = True
    while changed and len(poly) > 3:
        changed = False
        for i in range(len(poly)):
            a, b = poly[i], poly[(i + 1) % len(poly)]
            if math.hypot(b[0] - a[0], b[1] - a[1]) < min_edge:
                del poly[(i + 1) % len(poly)]
                changed = True
                break
    return poly


def polygon_area(poly: Sequence[Point2]) -> float:
    a = 0.0
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        a += p[0] * q[1] - q[0] * p[1]
    return a / 2.0


def polygon_perimeter(poly: Sequence[Point2]) -> float:
    return sum(
        math.dist(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))
    )


def clip_halfplane(poly: Sequence[Point2], n: Point2, c: float) -> list[Point2]:
    """Keep the part of a convex polygon where n·p <= c (Sutherland-Hodgman)."""
    out: list[Point2] = []
    count = len(poly)
    for i in range(count):
        p, q = poly[i], poly[(i + 1) % count]
        dp = n[0] * p[0] + n[1] * p[1] - c
        dq = n[0] * q[0] + n[1] * q[1] - c
        if dp <= 1e-9:
            out.append(p)
        if (dp < -1e-9 and dq > 1e-9) or (dp > 1e-9 and dq < -1e-9):
            t = dp / (dp - dq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def rect(u0: float, u1: float, v0: float, v1: float) -> list[Point2]:
    return [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]


def subtract_boxes(
    box: tuple[float, float, float, float], cuts: Sequence[tuple[float, float, float, float]]
) -> list[tuple[float, float, float, float]]:
    """Rectangle minus axis-aligned rectangles, returned as disjoint rectangles."""
    x0, x1, y0, y1 = box
    xs = {x0, x1}
    ys = {y0, y1}
    for cx0, cx1, cy0, cy1 in cuts:
        for v in (cx0, cx1):
            if x0 < v < x1:
                xs.add(v)
        for v in (cy0, cy1):
            if y0 < v < y1:
                ys.add(v)
    xs_s, ys_s = sorted(xs), sorted(ys)
    rows: list[tuple[float, float, float, float]] = []
    for j in range(len(ys_s) - 1):
        run_start = None
        for i in range(len(xs_s) - 1):
            mx = (xs_s[i] + xs_s[i + 1]) / 2
            my = (ys_s[j] + ys_s[j + 1]) / 2
            inside = any(c[0] <= mx <= c[1] and c[2] <= my <= c[3] for c in cuts)
            if not inside and run_start is None:
                run_start = xs_s[i]
            if inside and run_start is not None:
                rows.append((run_start, xs_s[i], ys_s[j], ys_s[j + 1]))
                run_start = None
        if run_start is not None:
            rows.append((run_start, xs_s[-1], ys_s[j], ys_s[j + 1]))
    return rows


def regular_polygon(radius: float, sides: int, phase: float = 0.0) -> list[Point2]:
    return [
        (
            radius * math.cos(phase + 2 * math.pi * i / sides),
            radius * math.sin(phase + 2 * math.pi * i / sides),
        )
        for i in range(sides)
    ]


def round_up(value: float, step: float) -> float:
    return math.ceil(value / step - 1e-9) * step
