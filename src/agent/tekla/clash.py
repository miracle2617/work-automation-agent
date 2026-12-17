"""Clash detection between modelled parts (separating-axis test on convex prisms).

Bolt holes are not modelled, so pairs that legitimately pass through each other
(anchor rods through base plates, nuts on rods) are excluded by role.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent.tekla.model import Part, Prism, SteelModel

_THROUGH = {"anchor", "nut", "washer"}


@dataclass
class Clash:
    a: str
    b: str
    depth: float
    where: tuple[float, float, float]

    def describe(self, model: SteelModel) -> str:
        pa, pb = model.parts[self.a], model.parts[self.b]
        x, y, z = self.where
        return (f"{pa.name}({pa.profile_string}, {pa.mark or pa.uid}) × {pb.name}({pb.profile_string}, {pb.mark or pb.uid}) "
                f"— 관입 {self.depth:.1f} mm @ ({x:.0f}, {y:.0f}, {z:.0f})")


class _Solid:
    __slots__ = ("verts", "normals", "edges", "lo", "hi")

    def __init__(self, pr: Prism) -> None:
        f = pr.frame
        verts = []
        for w in (pr.z0, pr.z1):
            for u, v in pr.poly:
                p = f.to_global(u, v, w)
                verts.append((p.x, p.y, p.z))
        self.verts = verts
        ez = (f.ez.x, f.ez.y, f.ez.z)
        normals = [ez]
        edges = [ez]
        n = len(pr.poly)
        for i in range(n):
            (u0, v0), (u1, v1) = pr.poly[i], pr.poly[(i + 1) % n]
            e = f.ex * (u1 - u0) + f.ey * (v1 - v0)
            ln = e.length()
            if ln < 1e-9:
                continue
            e = e * (1 / ln)
            edges.append((e.x, e.y, e.z))
            nn = e.cross(f.ez)
            normals.append((nn.x, nn.y, nn.z))
        self.normals = normals
        self.edges = edges
        xs = [p[0] for p in verts]
        ys = [p[1] for p in verts]
        zs = [p[2] for p in verts]
        self.lo = (min(xs), min(ys), min(zs))
        self.hi = (max(xs), max(ys), max(zs))


def _proj(verts, ax):
    vals = [v[0] * ax[0] + v[1] * ax[1] + v[2] * ax[2] for v in verts]
    return min(vals), max(vals)


def _penetration(a: _Solid, b: _Solid) -> float:
    for i in range(3):
        if a.hi[i] <= b.lo[i] or b.hi[i] <= a.lo[i]:
            return 0.0
    axes = list(a.normals) + list(b.normals)
    for ea in a.edges:
        for eb in b.edges:
            c = (ea[1] * eb[2] - ea[2] * eb[1], ea[2] * eb[0] - ea[0] * eb[2], ea[0] * eb[1] - ea[1] * eb[0])
            ln = (c[0] ** 2 + c[1] ** 2 + c[2] ** 2) ** 0.5
            if ln > 1e-6:
                axes.append((c[0] / ln, c[1] / ln, c[2] / ln))
    depth = float("inf")
    for ax in axes:
        a0, a1 = _proj(a.verts, ax)
        b0, b1 = _proj(b.verts, ax)
        ov = min(a1, b1) - max(a0, b0)
        if ov <= 0:
            return 0.0
        depth = min(depth, ov)
    return depth


def _excluded(pa: Part, pb: Part) -> bool:
    roles = {pa.role, pb.role}
    if roles == {"rod", "turnbuckle"}:
        return True  # threaded engagement
    if roles & _THROUGH and (roles & {"base_plate", "anchor", "nut", "washer"}) and len(roles) <= 2:
        return True
    return False


def find_clashes(model: SteelModel, tolerance: float = 0.6) -> list[Clash]:
    solids: list[tuple[str, _Solid]] = []
    for uid, part in model.parts.items():
        for pr in part.prisms():
            solids.append((uid, _Solid(pr)))
    solids.sort(key=lambda t: t[1].lo[0])
    found: dict[tuple[str, str], Clash] = {}
    active: list[tuple[str, _Solid]] = []
    for uid, s in solids:
        active = [t for t in active if t[1].hi[0] > s.lo[0]]
        for uid2, s2 in active:
            if uid2 == uid:
                continue
            key = (uid, uid2) if uid < uid2 else (uid2, uid)
            if key in found and found[key].depth > 5:
                continue
            if _excluded(model.parts[uid], model.parts[uid2]):
                continue
            d = _penetration(s, s2)
            if d > tolerance:
                where = tuple((max(s.lo[i], s2.lo[i]) + min(s.hi[i], s2.hi[i])) / 2 for i in range(3))
                if key not in found or found[key].depth < d:
                    found[key] = Clash(key[0], key[1], d, where)  # type: ignore[arg-type]
        active.append((uid, s))
    return sorted(found.values(), key=lambda c: -c.depth)


# ---------------------------------------------------------------- bolt checks
@dataclass
class BoltIssue:
    group: str
    part: str
    kind: str  # "miss" (bolt does not pass through the part) | "edge" (edge distance too small)
    value: float
    where: tuple[float, float, float]

    def describe(self, model: SteelModel) -> str:
        p = model.parts[self.part]
        x, y, z = self.where
        what = "볼트가 부재를 관통하지 않음" if self.kind == "miss" else f"연단거리 부족 {self.value:.0f} mm"
        return f"{self.group} → {p.name}({p.profile_string}): {what} @ ({x:.0f}, {y:.0f}, {z:.0f})"


def _inside(pr: Prism, p) -> bool:
    u, v, w = pr.frame.to_local(p)
    lo, hi = min(pr.z0, pr.z1), max(pr.z0, pr.z1)
    if w < lo - 0.3 or w > hi + 0.3:
        return False
    n = len(pr.poly)
    area = sum(pr.poly[i][0] * pr.poly[(i + 1) % n][1] - pr.poly[(i + 1) % n][0] * pr.poly[i][1] for i in range(n))
    sign = 1.0 if area > 0 else -1.0
    for i in range(n):
        (x0, y0), (x1, y1) = pr.poly[i], pr.poly[(i + 1) % n]
        if sign * ((x1 - x0) * (v - y0) - (y1 - y0) * (u - x0)) < -0.3 * ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5:
            return False
    return True


def _line_interval(pr: Prism, p, a) -> tuple[float, float] | None:
    """Parameter interval [t0, t1] where p + a·t lies inside the convex prism."""
    f = pr.frame
    pu, pv, pw = f.to_local(p)
    au, av, aw = a.dot(f.ex), a.dot(f.ey), a.dot(f.ez)
    t0, t1 = -1e18, 1e18
    lo, hi = min(pr.z0, pr.z1), max(pr.z0, pr.z1)
    cons = [((0.0, 0.0, 1.0), hi), ((0.0, 0.0, -1.0), -lo)]
    n = len(pr.poly)
    area = sum(pr.poly[i][0] * pr.poly[(i + 1) % n][1] - pr.poly[(i + 1) % n][0] * pr.poly[i][1] for i in range(n))
    sign = 1.0 if area > 0 else -1.0
    for i in range(n):
        (x0, y0), (x1, y1) = pr.poly[i], pr.poly[(i + 1) % n]
        ex, ey = x1 - x0, y1 - y0
        ln = (ex * ex + ey * ey) ** 0.5
        if ln < 1e-9:
            continue
        nx, ny = sign * ey / ln, -sign * ex / ln  # outward normal
        cons.append(((nx, ny, 0.0), nx * x0 + ny * y0))
    for (nx, ny, nz), c in cons:
        val = nx * pu + ny * pv + nz * pw
        rate = nx * au + ny * av + nz * aw
        if abs(rate) < 1e-12:
            if val > c + 0.3:
                return None
            continue
        t = (c + 0.3 - val) / rate
        if rate > 0:
            t1 = min(t1, t)
        else:
            t0 = max(t0, t)
    return (t0, t1) if t1 >= t0 else None


def check_bolts(model: SteelModel, edge_factor: float = 1.2) -> list[BoltIssue]:
    """Every bolt must pass through every part of its group with edge distance >= edge_factor * d.

    Anchor groups (one washer per rod) only require each part to be hit by at least one bolt.
    """
    import math

    issues: list[BoltIssue] = []
    cache: dict[str, list[Prism]] = {}
    for g in model.bolts:
        positions = g.positions()
        min_edge = (edge_factor * g.diameter if g.kind == "bolt" else 1.0 * g.diameter) - 0.5
        a = g.normal
        e1 = g.xdir
        e2 = a.cross(e1).unit()
        dirs = [e1 * math.cos(2 * math.pi * k / 12) + e2 * math.sin(2 * math.pi * k / 12) for k in range(12)]
        half = g.grip / 2 + 1.0
        for uid in g.parts:
            part = model.parts[uid]
            if uid not in cache:
                cache[uid] = part.prisms()
            prisms = cache[uid]
            hits = 0
            pending: list[BoltIssue] = []
            for pos in positions:
                q_in = None
                for pr in prisms:
                    iv = _line_interval(pr, pos, a)
                    if iv is None:
                        continue
                    t0, t1 = max(iv[0], -half), min(iv[1], half)
                    if t1 >= t0:
                        q_in = pos + a * ((t0 + t1) / 2)
                        break
                if q_in is None:
                    pending.append(BoltIssue(g.uid, uid, "miss", 0.0, pos.tuple(0)))
                    continue
                hits += 1
                worst = None
                for d in dirs:
                    if not any(_inside(pr, q_in + d * min_edge) for pr in prisms):
                        lo, hi = 0.0, min_edge
                        for _ in range(8):
                            mid = (lo + hi) / 2
                            if any(_inside(pr, q_in + d * mid) for pr in prisms):
                                lo = mid
                            else:
                                hi = mid
                        worst = lo if worst is None else min(worst, lo)
                if worst is not None:
                    issues.append(BoltIssue(g.uid, uid, "edge", worst, pos.tuple(0)))
            if g.kind == "anchor":
                if hits == 0:
                    issues.extend(pending[:1])
            else:
                issues.extend(pending)
    return issues
