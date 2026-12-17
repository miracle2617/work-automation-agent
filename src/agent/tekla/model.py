"""Steel model: parts, bolt groups, welds, assemblies and Tekla-style numbering.

Geometry conventions (mm, global coordinates):
- Profile members run start → end; ``up`` is the profile depth direction (web).
- Plates are convex polygons on a mid-plane frame with a thickness.
- Bolt groups lie on the centre of their ply stack; ``normal`` is the bolt axis.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Iterable

from agent.tekla.catalog import BOLTS, STEEL_DENSITY, Profile
from agent.tekla.geometry import (
    Frame,
    Vec3,
    clip_halfplane,
    member_frame,
    polygon_area,
    rect,
    regular_polygon,
    subtract_boxes,
)

ROLE_PRIORITY = {
    "column": 10,
    "wind_column": 9,
    "rafter": 8,
    "girder": 7,
    "beam": 6,
    "strut": 6,
    "brace": 5,
    "purlin": 4,
    "girt": 4,
    "rod": 3,
    "anchor": 2,
}


@dataclass
class Prism:
    frame: Frame
    poly: list[tuple[float, float]]
    z0: float
    z1: float

    @property
    def volume(self) -> float:
        return abs(polygon_area(self.poly)) * abs(self.z1 - self.z0)


@dataclass
class Part:
    uid: str
    role: str
    name: str
    material: str
    tekla_class: str
    part_prefix: str
    asm_prefix: str
    # profile member
    profile: Profile | None = None
    start: Vec3 | None = None
    end: Vec3 | None = None
    up: Vec3 | None = None
    fittings: list[tuple[Vec3, Vec3]] = field(default_factory=list)  # (point, normal → removed side)
    copes: list[tuple[float, float, float, float]] = field(default_factory=list)  # local x0,x1,y0,y1
    # plate
    frame: Frame | None = None
    poly: list[tuple[float, float]] | None = None
    thickness: float = 0.0
    # metadata
    level: str = ""
    grid: str = ""
    connection: str = ""
    remark: str = ""
    # numbering (filled by SteelModel.number)
    mark: str = ""
    assembly: str = ""
    assembly_mark: str = ""

    @property
    def is_plate(self) -> bool:
        return self.poly is not None

    @property
    def mframe(self) -> Frame:
        assert self.start is not None and self.end is not None and self.up is not None
        return member_frame(self.start, self.end, self.up)

    @property
    def axis_length(self) -> float:
        assert self.start is not None and self.end is not None
        return (self.end - self.start).length()

    def outline(self) -> list[Vec3]:
        assert self.frame is not None and self.poly is not None
        return [self.frame.to_global(u, v) for u, v in self.poly]

    @property
    def profile_string(self) -> str:
        if self.is_plate:
            return f"PL{self.thickness:g}"
        assert self.profile is not None
        return self.profile.name

    # ------------------------------------------------------------ geometry
    def local_fittings(self) -> list[tuple[tuple[float, float], float]]:
        f = self.mframe
        out = []
        for point, normal in self.fittings:
            nl = (normal.dot(f.ex), normal.dot(f.ey))
            if abs(normal.dot(f.ez)) > 1e-6:
                raise ValueError(f"{self.uid}: fitting plane must contain the member width axis")
            px, py, _ = f.to_local(point)
            out.append((nl, nl[0] * px + nl[1] * py))
        return out

    def prisms(self) -> list[Prism]:
        if self.is_plate:
            assert self.frame is not None and self.poly is not None
            return [Prism(self.frame, list(self.poly), -self.thickness / 2, self.thickness / 2)]
        p = self.profile
        assert p is not None
        f = self.mframe
        L = self.axis_length
        if p.kind == "RB":
            rf = Frame(self.start, f.ey, f.ez, f.ex)  # type: ignore[arg-type]
            return [Prism(rf, regular_polygon(p.h / 2, 16), 0.0, L)]
        h, b, tw, tf = p.h, p.b, p.tw, p.tf
        comps = [
            ((h / 2 - tf, h / 2), b / 2),
            ((-h / 2, -h / 2 + tf), b / 2),
            ((-h / 2 + tf, h / 2 - tf), tw / 2),
        ]
        fits = self.local_fittings()
        x_lo, x_hi = 0.0, L
        for (nx, _ny), c in fits:
            if abs(nx) < 1e-9:
                continue
            xs = c / nx
            reach = 2 * h + 200.0
            if xs > L / 2:
                x_hi = max(x_hi, xs + reach)
            else:
                x_lo = min(x_lo, xs - reach)
        out: list[Prism] = []
        for (y0, y1), half in comps:
            if self.copes:
                polys = [rect(*bx) for bx in subtract_boxes((x_lo, x_hi, y0, y1), self.copes)]
            else:
                polys = [rect(x_lo, x_hi, y0, y1)]
            for poly in polys:
                for n, c in fits:
                    poly = clip_halfplane(poly, n, c)
                if len(poly) >= 3 and abs(polygon_area(poly)) > 1.0:
                    out.append(Prism(f, poly, -half, half))
        return out

    def extent_x(self) -> tuple[float, float]:
        xs = [u for pr in self.prisms() for u, _ in pr.poly]
        return min(xs), max(xs)

    @property
    def length(self) -> float:
        if self.is_plate:
            assert self.poly is not None
            us = [u for u, _ in self.poly]
            vs = [v for _, v in self.poly]
            return max(max(us) - min(us), max(vs) - min(vs))
        x0, x1 = self.extent_x()
        return x1 - x0

    @property
    def plate_dims(self) -> tuple[float, float]:
        assert self.poly is not None
        us = [u for u, _ in self.poly]
        vs = [v for _, v in self.poly]
        a, b = max(us) - min(us), max(vs) - min(vs)
        return (max(a, b), min(a, b))

    @property
    def weight(self) -> float:
        vol = sum(pr.volume for pr in self.prisms())
        if not self.is_plate and self.profile is not None and self.profile.kind == "H":
            p = self.profile
            a_no_fillet = 2 * p.b * p.tf + (p.h - 2 * p.tf) * p.tw
            vol = vol / a_no_fillet * p.A
        return vol * STEEL_DENSITY

    @property
    def area_m2(self) -> float:
        """Paint area (both faces for plates)."""
        if self.is_plate:
            assert self.poly is not None
            return 2 * abs(polygon_area(self.poly)) / 1e6
        assert self.profile is not None
        return self.profile.paint_perimeter * self.length / 1e6

    def description(self) -> str:
        if self.is_plate:
            a, b = self.plate_dims
            return f"PL-{self.thickness:g}x{b:.0f}x{a:.0f}"
        return self.profile_string

    def signature(self) -> tuple:
        """Geometry key for numbering identical parts."""
        if self.is_plate:
            assert self.poly is not None
            n = len(self.poly)
            edges = sorted(round(math.dist(self.poly[i], self.poly[(i + 1) % n])) for i in range(n))
            return ("PL", self.thickness, self.material, tuple(edges), round(abs(polygon_area(self.poly)) / 100))
        polys = []
        for pr in self.prisms():
            polys.append(tuple(sorted((round(u), round(v)) for u, v in pr.poly)))
        return (self.profile_string, self.material, round(self.length), tuple(sorted(polys)))

    def centroid(self) -> Vec3:
        if self.is_plate:
            pts = self.outline()
            s = Vec3()
            for p in pts:
                s = s + p
            return s * (1.0 / len(pts))
        assert self.start is not None and self.end is not None
        return (self.start + self.end) * 0.5


@dataclass
class BoltGroup:
    uid: str
    origin: Vec3
    xdir: Vec3
    normal: Vec3
    xs: list[float]
    ys: list[float]
    diameter: int
    grip: float
    parts: list[str]  # [part to be bolted, part to bolt to, *others]
    site: bool = True
    kind: str = "bolt"  # bolt | anchor (holes only, rods modelled as parts)
    hole_tolerance: float = 2.0
    connection: str = ""
    slotted: bool = False

    @property
    def ydir(self) -> Vec3:
        return self.normal.cross(self.xdir).unit()

    def positions(self) -> list[Vec3]:
        yd = self.ydir
        return [self.origin + self.xdir * x + yd * y for x in self.xs for y in self.ys]

    @property
    def count(self) -> int:
        return len(self.xs) * len(self.ys)

    @property
    def length(self) -> float:
        if self.kind == "anchor":
            return 0.0
        return BOLTS[self.diameter].length_for(self.grip)

    @property
    def grade(self) -> str:
        return "F10T" if self.kind == "bolt" else "SS275"


@dataclass
class Weld:
    uid: str
    main: str
    secondary: str
    size: float
    length: float
    shop: bool = True
    kind: str = "fillet"  # fillet | cjp
    both_sides: bool = True
    connection: str = ""


@dataclass
class Connection:
    uid: str
    kind: str
    description: str
    parts: list[str]
    data: dict = field(default_factory=dict)


@dataclass
class SteelModel:
    name: str
    grid_x: list[tuple[str, float]] = field(default_factory=list)
    grid_y: list[tuple[str, float]] = field(default_factory=list)
    levels: list[tuple[str, float]] = field(default_factory=list)
    parts: dict[str, Part] = field(default_factory=dict)
    bolts: list[BoltGroup] = field(default_factory=list)
    welds: list[Weld] = field(default_factory=list)
    connections: list[Connection] = field(default_factory=list)
    _counters: dict[str, int] = field(default_factory=lambda: defaultdict(int))

    def _uid(self, prefix: str) -> str:
        self._counters[prefix] += 1
        return f"{prefix}{self._counters[prefix]}"

    # ------------------------------------------------------------ builders
    def member(
        self,
        role: str,
        name: str,
        profile: Profile,
        start: Vec3,
        end: Vec3,
        up: Vec3,
        material: str,
        cls: str,
        prefix: str,
        **meta,
    ) -> Part:
        part = Part(
            uid=self._uid("M"),
            role=role,
            name=name,
            material=material,
            tekla_class=cls,
            part_prefix=prefix.lower(),
            asm_prefix=prefix.upper(),
            profile=profile,
            start=start,
            end=end,
            up=up,
            **meta,
        )
        self.parts[part.uid] = part
        return part

    def plate(
        self,
        role: str,
        name: str,
        frame: Frame,
        poly: Iterable[tuple[float, float]],
        thickness: float,
        material: str,
        cls: str = "1",
        prefix: str = "pl",
        asm_prefix: str = "PL",
        **meta,
    ) -> Part:
        part = Part(
            uid=self._uid("P"),
            role=role,
            name=name,
            material=material,
            tekla_class=cls,
            part_prefix=prefix.lower(),
            asm_prefix=asm_prefix.upper(),
            frame=frame,
            poly=[(float(u), float(v)) for u, v in poly],
            thickness=float(thickness),
            **meta,
        )
        self.parts[part.uid] = part
        return part

    def bolt(
        self,
        origin: Vec3,
        xdir: Vec3,
        normal: Vec3,
        xs: list[float],
        ys: list[float],
        diameter: int,
        grip: float,
        parts: list[Part],
        site: bool = True,
        kind: str = "bolt",
        connection: str = "",
        tolerance: float | None = None,
        slotted: bool = False,
    ) -> BoltGroup:
        group = BoltGroup(
            uid=self._uid("BG"),
            origin=origin,
            xdir=xdir.unit(),
            normal=normal.unit(),
            xs=list(xs),
            ys=list(ys),
            diameter=diameter,
            grip=grip,
            parts=[p.uid for p in parts],
            site=site,
            kind=kind,
            hole_tolerance=tolerance if tolerance is not None else (2.0 if diameter <= 24 else 3.0),
            connection=connection,
            slotted=slotted,
        )
        self.bolts.append(group)
        return group

    def weld(self, main: Part, secondary: Part, size: float, length: float, shop: bool = True,
             kind: str = "fillet", connection: str = "", both_sides: bool = True) -> Weld:
        w = Weld(self._uid("W"), main.uid, secondary.uid, float(size), float(length), shop, kind, both_sides, connection)
        self.welds.append(w)
        return w

    def remove(self, part: Part) -> None:
        """Delete a part together with its welds and its references in bolt groups/connections."""
        uid = part.uid
        self.parts.pop(uid, None)
        self.welds = [w for w in self.welds if uid not in (w.main, w.secondary)]
        for b in self.bolts:
            if uid in b.parts:
                b.parts = [u for u in b.parts if u != uid]
        for c in self.connections:
            if uid in c.parts:
                c.parts = [u for u in c.parts if u != uid]

    def connection(self, kind: str, description: str, parts: list[Part], **data) -> Connection:
        c = Connection(self._uid("CN"), kind, description, [p.uid for p in parts], data)
        self.connections.append(c)
        return c

    # ------------------------------------------------------------ numbering
    def assemblies(self) -> dict[str, list[str]]:
        parent = {uid: uid for uid in self.parts}

        def find(a: str) -> str:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for w in self.welds:
            if w.shop and w.main in parent and w.secondary in parent:
                ra, rb = find(w.main), find(w.secondary)
                if ra != rb:
                    parent[rb] = ra
        groups: dict[str, list[str]] = defaultdict(list)
        for uid in self.parts:
            groups[find(uid)].append(uid)
        out: dict[str, list[str]] = {}
        for members in groups.values():
            main = max(
                members,
                key=lambda u: (
                    ROLE_PRIORITY.get(self.parts[u].role, 0),
                    self.parts[u].weight,
                    -int(self.parts[u].uid[1:]) if self.parts[u].uid[1:].isdigit() else 0,
                ),
            )
            out[main] = [main] + [m for m in members if m != main]
        return out

    def number(self) -> None:
        """Tekla-like numbering: identical parts → same mark; identical assemblies → same mark."""
        sig_marks: dict[tuple, str] = {}
        counters: dict[str, int] = defaultdict(int)
        for part in sorted(self.parts.values(), key=lambda p: (p.part_prefix, -ROLE_PRIORITY.get(p.role, 0), p.uid)):
            key = (part.part_prefix,) + part.signature()
            if key not in sig_marks:
                counters[part.part_prefix] += 1
                sig_marks[key] = f"{part.part_prefix}{counters[part.part_prefix]}"
            part.mark = sig_marks[key]
        asm_sigs: dict[tuple, str] = {}
        asm_counters: dict[str, int] = defaultdict(int)
        for main_uid, members in sorted(self.assemblies().items(), key=lambda kv: self.parts[kv[0]].uid):
            main = self.parts[main_uid]
            frame = main.mframe if not main.is_plate else main.frame
            assert frame is not None
            sec = []
            for uid in members[1:]:
                p = self.parts[uid]
                c = frame.to_local(p.centroid())
                sec.append((p.mark, tuple(round(v / 2) for v in c)))
            key = (main.asm_prefix, main.mark, tuple(sorted(sec)))
            if key not in asm_sigs:
                asm_counters[main.asm_prefix] += 1
                asm_sigs[key] = f"{main.asm_prefix}{asm_counters[main.asm_prefix]}"
            for uid in members:
                self.parts[uid].assembly = main_uid
                self.parts[uid].assembly_mark = asm_sigs[key]

    # ------------------------------------------------------------ summaries
    @property
    def total_weight(self) -> float:
        return sum(p.weight for p in self.parts.values())

    def bolt_count(self) -> int:
        return sum(b.count for b in self.bolts if b.kind == "bolt")

    def stats(self) -> dict[str, float]:
        roles: dict[str, int] = defaultdict(int)
        for p in self.parts.values():
            roles["plate" if p.is_plate else p.role] += 1
        return {
            "parts": len(self.parts),
            "members": sum(1 for p in self.parts.values() if not p.is_plate),
            "plates": sum(1 for p in self.parts.values() if p.is_plate),
            "bolts": self.bolt_count(),
            "bolt_groups": len(self.bolts),
            "anchors": sum(b.count for b in self.bolts if b.kind == "anchor"),
            "welds": len(self.welds),
            "connections": len(self.connections),
            "weight_t": self.total_weight / 1000,
            **{f"n_{k}": v for k, v in roles.items()},
        }
