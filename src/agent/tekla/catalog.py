"""Steel catalog: KS rolled H-sections, round bars, plates, steel grades, F10T bolts.

Section properties are *computed from the nominal dimensions* (including the
root fillets) so that every number used by the design engine is traceable.
Values match published KS D 3502 tables within ~1 %.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import cached_property

STEEL_DENSITY = 7.85e-6  # kg/mm^3
E_STEEL = 205000.0  # MPa (KDS 41 31)

# (h, b, tw, tf, r) — KS D 3502 rolled H-shapes in common Korean use
_KS_H = [
    # narrow flange (beams)
    (150, 75, 5, 7, 8),
    (198, 99, 4.5, 7, 11),
    (200, 100, 5.5, 8, 11),
    (248, 124, 5, 8, 12),
    (250, 125, 6, 9, 12),
    (298, 149, 5.5, 8, 13),
    (300, 150, 6.5, 9, 13),
    (346, 174, 6, 9, 14),
    (350, 175, 7, 11, 14),
    (396, 199, 7, 11, 16),
    (400, 200, 8, 13, 16),
    (446, 199, 8, 12, 18),
    (450, 200, 9, 14, 18),
    (496, 199, 9, 14, 20),
    (500, 200, 10, 16, 20),
    (596, 199, 10, 15, 22),
    (600, 200, 11, 17, 22),
    (692, 300, 13, 20, 18),
    (700, 300, 13, 24, 18),
    (792, 300, 14, 22, 18),
    (800, 300, 14, 26, 18),
    (900, 300, 16, 28, 18),
    # medium flange
    (194, 150, 6, 9, 13),
    (244, 175, 7, 11, 16),
    (294, 200, 8, 12, 18),
    (340, 250, 9, 14, 20),
    (390, 300, 10, 16, 22),
    (440, 300, 11, 18, 24),
    (488, 300, 11, 18, 26),
    (588, 300, 12, 20, 28),
    # wide flange (columns, braces)
    (100, 100, 6, 8, 10),
    (125, 125, 6.5, 9, 10),
    (150, 150, 7, 10, 11),
    (175, 175, 7.5, 11, 12),
    (200, 200, 8, 12, 13),
    (250, 250, 9, 14, 16),
    (300, 300, 10, 15, 18),
    (350, 350, 12, 19, 20),
    (400, 400, 13, 21, 22),
    (414, 405, 18, 28, 22),
    (428, 407, 20, 35, 22),
    (458, 417, 30, 50, 22),
    (498, 432, 45, 70, 22),
]

# Welded built-up H sections (BH) for long-span rafters / portal columns beyond the rolled range.
# r = 0 marks a built-up section (no root fillet); Tekla uses the parametric HI profile for them.
_BUILT_UP_H = [
    (950, 300, 16, 28),
    (1000, 350, 16, 32),
    (1100, 350, 19, 32),
    (1200, 400, 19, 36),
    (1300, 400, 22, 40),
    (1400, 450, 22, 40),
    (1500, 450, 25, 45),
]

ROUND_BARS = [16, 20, 22, 24, 27, 30, 33, 36, 39, 42]
PLATE_THICKNESSES = [6, 8, 9, 10, 12, 14, 16, 19, 22, 25, 28, 32, 36, 40, 45, 50, 55, 60]


def _fmt(v: float) -> str:
    return f"{v:g}"


@dataclass(frozen=True)
class Profile:
    kind: str  # "H" or "RB" (round bar)
    h: float
    b: float
    tw: float = 0.0
    tf: float = 0.0
    r: float = 0.0

    # ---------------------------------------------------------- naming
    @property
    def name(self) -> str:
        if self.kind == "RB":
            return f"D{_fmt(self.h)}"
        prefix = "BH" if self.built_up else "H"
        return f"{prefix}-{_fmt(self.h)}x{_fmt(self.b)}x{_fmt(self.tw)}x{_fmt(self.tf)}"

    @property
    def built_up(self) -> bool:
        return self.kind == "H" and self.r == 0

    @property
    def tekla_candidates(self) -> list[str]:
        """Catalog names tried in order inside Tekla (KS / JIS style environments)."""
        if self.kind == "RB":
            return [f"D{_fmt(self.h)}"]
        h, b, tw, tf = (_fmt(v) for v in (self.h, self.b, self.tw, self.tf))
        if self.built_up:
            return [f"BH{h}*{b}*{tw}*{tf}", f"BH-{h}X{b}X{tw}X{tf}", self.tekla_parametric]
        return [
            f"H{h}*{b}*{tw}*{tf}",
            f"H-{h}X{b}X{tw}X{tf}",
            f"H-{h}x{b}x{tw}x{tf}",
            f"H{h}X{b}X{tw}X{tf}",
            f"H{h}x{b}x{tw}x{tf}",
        ]

    @property
    def tekla_parametric(self) -> str:
        """Parametric fallback that exists in every Tekla environment."""
        if self.kind == "RB":
            return f"D{_fmt(self.h)}"
        return f"HI{_fmt(self.h)}-{_fmt(self.tw)}-{_fmt(self.tf)}*{_fmt(self.b)}"

    # ---------------------------------------------------------- properties
    @cached_property
    def _fillet(self) -> tuple[float, float]:
        area = (1 - math.pi / 4) * self.r**2
        return area, 0.2234 * self.r

    @cached_property
    def A(self) -> float:  # mm^2
        if self.kind == "RB":
            return math.pi * self.h**2 / 4
        return 2 * self.b * self.tf + (self.h - 2 * self.tf) * self.tw + 4 * self._fillet[0]

    @cached_property
    def Ix(self) -> float:
        if self.kind == "RB":
            return math.pi * self.h**4 / 64
        h, b, tw, tf = self.h, self.b, self.tw, self.tf
        af, cf = self._fillet
        hw = h - 2 * tf
        flanges = 2 * (b * tf**3 / 12 + b * tf * ((h - tf) / 2) ** 2)
        web = tw * hw**3 / 12
        fil = 4 * af * (h / 2 - tf - cf) ** 2
        return flanges + web + fil

    @cached_property
    def Iy(self) -> float:
        if self.kind == "RB":
            return self.Ix
        h, b, tw, tf = self.h, self.b, self.tw, self.tf
        af, cf = self._fillet
        return 2 * tf * b**3 / 12 + (h - 2 * tf) * tw**3 / 12 + 4 * af * (tw / 2 + cf) ** 2

    @cached_property
    def Zx(self) -> float:  # plastic modulus
        if self.kind == "RB":
            return self.h**3 / 6
        h, b, tw, tf = self.h, self.b, self.tw, self.tf
        af, cf = self._fillet
        return b * tf * (h - tf) + tw * (h - 2 * tf) ** 2 / 4 + 4 * af * (h / 2 - tf - cf)

    @cached_property
    def Zy(self) -> float:
        if self.kind == "RB":
            return self.Zx
        h, b, tw, tf = self.h, self.b, self.tw, self.tf
        af, cf = self._fillet
        return tf * b**2 / 2 + (h - 2 * tf) * tw**2 / 4 + 4 * af * (tw / 2 + cf)

    @property
    def Sx(self) -> float:
        return self.Ix / (self.h / 2)

    @property
    def Sy(self) -> float:
        return self.Iy / (self.b / 2)

    @property
    def rx(self) -> float:
        return math.sqrt(self.Ix / self.A)

    @property
    def ry(self) -> float:
        return math.sqrt(self.Iy / self.A)

    @property
    def J(self) -> float:
        if self.kind == "RB":
            return math.pi * self.h**4 / 32
        return (2 * self.b * self.tf**3 + (self.h - self.tf) * self.tw**3) / 3

    @property
    def Cw(self) -> float:
        if self.kind == "RB":
            return 0.0
        return self.Iy * (self.h - self.tf) ** 2 / 4

    @property
    def weight(self) -> float:  # kg/m
        return self.A * STEEL_DENSITY * 1000

    @property
    def web_clear(self) -> float:
        """Flat web depth between fillets."""
        return self.h - 2 * self.tf - 2 * self.r

    @property
    def paint_perimeter(self) -> float:  # mm (approx. surface per unit length)
        if self.kind == "RB":
            return math.pi * self.h
        return 2 * self.h + 4 * self.b - 2 * self.tw


H_SECTIONS: list[Profile] = sorted(
    [Profile("H", *dims) for dims in _KS_H] + [Profile("H", *dims) for dims in _BUILT_UP_H], key=lambda p: p.weight
)


def round_bar(d: float) -> Profile:
    return Profile("RB", d, d)


def find_h(text: str) -> Profile | None:
    """Parse 'H-400x200x8x13', 'H400*200', 'H 300X300' to the nearest KS section."""
    nums = [float(v) for v in re.findall(r"\d+(?:\.\d+)?", text)]
    if len(nums) < 2:
        return None
    h, b = nums[0], nums[1]
    exact = [p for p in H_SECTIONS if p.h == h and p.b == b]
    if len(nums) >= 4:
        for p in exact:
            if p.tw == nums[2] and p.tf == nums[3]:
                return p
    if exact:
        return exact[0]
    return min(H_SECTIONS, key=lambda p: abs(p.h - h) + abs(p.b - b) * 0.8)


def plate_thickness(required: float, minimum: float = 6.0) -> float:
    need = max(required, minimum)
    for t in PLATE_THICKNESSES:
        if t >= need - 1e-6:
            return float(t)
    return float(PLATE_THICKNESSES[-1])


# ------------------------------------------------------------------ steels
@dataclass(frozen=True)
class SteelGrade:
    name: str
    fy: float  # MPa, t <= 16
    fu: float
    tekla_candidates: tuple[str, ...]

    def fy_for(self, t: float) -> float:
        if t <= 16:
            return self.fy
        if t <= 40:
            return self.fy - 10
        return self.fy - 30


STEEL_GRADES: dict[str, SteelGrade] = {
    g.name: g
    for g in (
        SteelGrade("SS275", 275, 410, ("SS275", "SS400", "S275JR", "S275", "S235JR")),
        SteelGrade("SM275", 275, 410, ("SM275A", "SM275", "SM400A", "S275J0", "S275")),
        SteelGrade("SN275", 275, 410, ("SN275B", "SN275", "SN400B", "S275J0", "S275")),
        SteelGrade("SM355", 355, 490, ("SM355A", "SM355", "SM490A", "S355JR", "S355J2", "S355")),
        SteelGrade("SN355", 355, 490, ("SN355B", "SN355", "SN490B", "S355J2", "S355")),
        SteelGrade("SHN355", 355, 490, ("SHN355", "SHN490", "SN490B", "S355J2", "S355")),
        SteelGrade("SM460", 460, 570, ("SM460", "SM570", "S460M", "S460")),
        SteelGrade("SS400", 235, 400, ("SS400", "S235JR", "S235")),
        SteelGrade("SM490", 325, 490, ("SM490A", "SM490", "S355JR", "S355")),
    )
}

GRADE_ALIASES = {"S275": "SS275", "S355": "SM355", "SHN490": "SHN355", "SN490": "SN355", "SN400": "SN275"}


def steel(name: str | None) -> SteelGrade:
    key = (name or "SS275").upper().replace(" ", "")
    key = GRADE_ALIASES.get(key, key)
    return STEEL_GRADES.get(key, STEEL_GRADES["SS275"])


# ------------------------------------------------------------------ bolts
@dataclass(frozen=True)
class BoltSpec:
    d: int
    slip_kn: float  # design slip resistance per shear plane (F10T, mu=0.5, KDS 41 31)
    tension_kn: float  # design tensile strength 0.75 * 0.75 Fu Ab
    shear_kn: float  # bearing type, threads included, per plane
    pitch: float
    edge: float
    gauge: float
    head_k: float
    nut_m: float
    across_flats: float
    washer_t: float
    washer_d: float
    thread_p: float

    @property
    def hole(self) -> float:
        return self.d + (2 if self.d <= 24 else 3)

    @property
    def area(self) -> float:
        return math.pi * self.d**2 / 4

    def length_for(self, grip: float) -> float:
        raw = grip + 2 * self.washer_t + self.nut_m + 3 * self.thread_p
        return math.ceil(raw / 5.0) * 5.0


_T0 = {16: 106.0, 20: 165.0, 22: 205.0, 24: 238.0, 27: 310.0}
BOLTS: dict[int, BoltSpec] = {}
for _d, _pitch, _edge, _gauge, _k, _m, _s, _wt, _wd, _p in (
    (16, 60, 35, 90, 10, 16, 27, 4.5, 32, 2.0),
    (20, 70, 40, 100, 13, 20, 32, 4.5, 40, 2.5),
    (22, 75, 45, 110, 14, 22, 36, 6.0, 44, 2.5),
    (24, 80, 50, 120, 15, 24, 41, 6.0, 48, 3.0),
    (27, 90, 55, 130, 17, 27, 46, 6.0, 52, 3.0),
):
    _ab = math.pi * _d**2 / 4
    BOLTS[_d] = BoltSpec(
        d=_d,
        slip_kn=1.0 * 0.5 * _T0[_d],
        tension_kn=0.75 * 0.75 * 1000 * _ab / 1000,
        shear_kn=0.75 * 400 * _ab / 1000,
        pitch=_pitch,
        edge=_edge,
        gauge=_gauge,
        head_k=_k,
        nut_m=_m,
        across_flats=_s,
        washer_t=_wt,
        washer_d=_wd,
        thread_p=_p,
    )

BOLT_GRADE = "F10T"
BOLT_STANDARD_CANDIDATES = ("F10T", "KS F10T", "KSF10T", "S10T", "TS", "HS10.9", "HSFG10.9", "10.9", "7990", "4017", "4014")
