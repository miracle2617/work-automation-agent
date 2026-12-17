"""Preliminary steel design (KDS 41 10 15 loads, KDS 41 31 / AISC 360 LRFD checks).

This is an automated *preliminary* design used to size members and
connections for the 3D model. Final design must be verified by a licensed
structural engineer (구조기술사) with a full analysis model.

Units inside this module: kN, m, kN·m for forces; mm for geometry; MPa stresses.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Iterable

from agent.tekla.catalog import (
    BOLTS,
    E_STEEL,
    H_SECTIONS,
    ROUND_BARS,
    Profile,
    find_h,
    plate_thickness,
    round_bar,
    steel,
)
from agent.tekla.frame2d import Frame2D, LoadCase, combine
from agent.tekla.spec import BuildingSpec

PHI_B, PHI_C, PHI_V, PHI_T = 0.9, 0.9, 1.0, 0.9
FEXX = 490.0  # MPa, E49xx electrodes


# ====================================================================== members
def beam_family() -> list[Profile]:
    return [p for p in H_SECTIONS if p.h / p.b >= 1.25]


def column_family() -> list[Profile]:
    return [p for p in H_SECTIONS if p.h / p.b <= 1.1 and p.h >= 150]


def brace_family() -> list[Profile]:
    return [p for p in H_SECTIONS if p.h / p.b <= 1.1 and 150 <= p.h <= 400]


def flexure_capacity(p: Profile, fy: float, lb_mm: float = 0.0, cb: float = 1.0) -> float:
    """φMn (kN·m) about the strong axis incl. LTB and flange local buckling."""
    E = E_STEEL
    mp = fy * p.Zx
    lam = p.b / (2 * p.tf)
    lam_p, lam_r = 0.38 * math.sqrt(E / fy), 1.0 * math.sqrt(E / fy)
    mn_flb = mp
    if lam > lam_p:
        mn_flb = mp - (mp - 0.7 * fy * p.Sx) * min(1.0, (lam - lam_p) / (lam_r - lam_p))
    mn_ltb = mp
    if lb_mm > 0:
        lp = 1.76 * p.ry * math.sqrt(E / fy)
        ho = p.h - p.tf
        rts = math.sqrt(math.sqrt(p.Iy * p.Cw) / p.Sx)
        jc = p.J / (p.Sx * ho)
        lr = 1.95 * rts * E / (0.7 * fy) * math.sqrt(jc + math.sqrt(jc**2 + 6.76 * (0.7 * fy / E) ** 2))
        if lb_mm > lp:
            if lb_mm <= lr:
                mn_ltb = cb * (mp - (mp - 0.7 * fy * p.Sx) * (lb_mm - lp) / (lr - lp))
            else:
                fcr = cb * math.pi**2 * E / (lb_mm / rts) ** 2 * math.sqrt(1 + 0.078 * jc * (lb_mm / rts) ** 2)
                mn_ltb = fcr * p.Sx
        mn_ltb = min(mn_ltb, mp)
    return PHI_B * min(mp, mn_flb, mn_ltb) / 1e6


def shear_capacity(p: Profile, fy: float) -> float:
    return PHI_V * 0.6 * fy * p.h * p.tw / 1e3


def compression_capacity(p: Profile, fy: float, klx_mm: float, kly_mm: float) -> float:
    """φPn (kN), flexural buckling (KDS 41 31 / AISC E3) with slender-element reduction."""
    E = E_STEEL
    slender = max(klx_mm / p.rx, kly_mm / p.ry)
    fe = math.pi**2 * E / max(slender, 1.0) ** 2
    q = 1.0
    if p.kind == "H":
        if p.b / (2 * p.tf) > 0.56 * math.sqrt(E / fy):
            q *= 0.85
        if (p.h - 2 * p.tf) / p.tw > 1.49 * math.sqrt(E / fy):
            q *= 0.85
    fyq = fy * q
    fcr = fyq * 0.658 ** (fyq / fe) if fyq / fe <= 2.25 else 0.877 * fe
    return PHI_C * fcr * p.A / 1e3


def tension_capacity(p: Profile, fy: float, fu: float, threaded: bool = False) -> float:
    if threaded:
        return 0.75 * 0.75 * fu * p.A / 1e3
    return min(PHI_T * fy * p.A, 0.75 * fu * 0.85 * p.A) / 1e3


def interaction(pu: float, pc: float, mu: float, mc: float) -> float:
    if pc <= 0 or mc <= 0:
        return 99.0
    r = abs(pu) / pc
    if r >= 0.2:
        return r + 8 / 9 * abs(mu) / mc
    return r / 2 + abs(mu) / mc


@dataclass
class MemberCheck:
    group: str
    role: str
    profile: str
    length_mm: float
    demand: str
    capacity: str
    ratio: float
    governing: str

    @property
    def ok(self) -> bool:
        return self.ratio <= 1.0 + 1e-6


@dataclass
class SimpleBeam:
    """Simply supported beam: UDL (kN/m) + point loads (kN at mm)."""

    span_mm: float
    w_factored: float
    w_live: float
    w_total_service: float
    points_factored: list[tuple[float, float]] = field(default_factory=list)
    points_live: list[tuple[float, float]] = field(default_factory=list)
    points_service: list[tuple[float, float]] = field(default_factory=list)

    def moment_shear(self) -> tuple[float, float]:
        L = self.span_mm / 1000
        ra = self.w_factored * L / 2 + sum(P * (self.span_mm - a) / self.span_mm for a, P in self.points_factored)
        rb = self.w_factored * L / 2 + sum(P * a / self.span_mm for a, P in self.points_factored)
        mmax = 0.0
        for k in range(41):
            x = L * k / 40
            m = ra * x - self.w_factored * x * x / 2 - sum(P * (x - a / 1000) for a, P in self.points_factored if a / 1000 < x)
            mmax = max(mmax, m)
        return mmax, max(ra, rb)

    def deflection(self, w: float, points: list[tuple[float, float]], I: float) -> float:
        L = self.span_mm
        d = 5 * w * L**4 / (384 * E_STEEL * I)
        x = L / 2
        for a, P in points:
            b = L - a
            if a < x:
                a, b = b, a
            d += P * 1000 * b * x * (L**2 - b**2 - x**2) / (6 * E_STEEL * I * L)
        return d


def check_simple_beam(beam: SimpleBeam, p: Profile, fy: float, self_weight: bool = True) -> tuple[float, str, float, float]:
    sw = p.weight * 9.81 / 1000 if self_weight else 0.0
    trial = SimpleBeam(
        beam.span_mm,
        beam.w_factored + 1.2 * sw,
        beam.w_live,
        beam.w_total_service + sw,
        beam.points_factored,
        beam.points_live,
        beam.points_service,
    )
    mu, vu = trial.moment_shear()
    r_m = mu / flexure_capacity(p, fy)
    r_v = vu / shear_capacity(p, fy)
    d_live = trial.deflection(trial.w_live, trial.points_live, p.Ix)
    d_tot = trial.deflection(trial.w_total_service, trial.points_service, p.Ix)
    r_dl = d_live / (beam.span_mm / 360)
    r_dt = d_tot / (beam.span_mm / 250)
    ratios = {"휨": r_m, "전단": r_v, "활하중처짐 L/360": r_dl, "전체처짐 L/250": r_dt}
    gov = max(ratios, key=ratios.get)
    return ratios[gov], gov, mu, vu


def select(
    family: Iterable[Profile],
    ok,
    min_h: float = 0,
    max_h: float = 1e9,
    preferred: str | None = None,
) -> Profile:
    if preferred:
        p = find_h(preferred)
        if p is not None:
            return p
    cands = [p for p in family if min_h <= p.h <= max_h]
    for p in sorted(cands, key=lambda q: (q.weight, q.h)):
        if ok(p):
            return p
    return max(cands or list(family), key=lambda q: q.weight)


# ====================================================================== loads
_FA = {"S1": (1.12, 1.12, 1.12), "S2": (1.4, 1.4, 1.3), "S3": (1.7, 1.5, 1.3), "S4": (1.6, 1.4, 1.2), "S5": (1.8, 1.3, 1.3)}
_FV = {"S1": (0.84, 0.84, 0.84), "S2": (1.5, 1.4, 1.3), "S3": (1.7, 1.6, 1.5), "S4": (2.2, 2.0, 1.8), "S5": (3.0, 2.7, 2.4)}


def _interp(table: tuple[float, float, float], s: float) -> float:
    pts = [(0.1, table[0]), (0.2, table[1]), (0.3, table[2])]
    if s <= 0.1:
        return table[0]
    if s >= 0.3:
        return table[2]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= s <= x1:
            return y0 + (y1 - y0) * (s - x0) / (x1 - x0)
    return table[1]


def seismic_cs(spec: BuildingSpec, height_m: float, system: str) -> dict[str, float]:
    site = spec.site_class if spec.site_class in _FA else "S4"
    s = spec.seismic_s
    fa, fv = _interp(_FA[site], s), _interp(_FV[site], s)
    sds, sd1 = s * 2.5 * fa * 2 / 3, s * fv * 2 / 3
    r = {"ocbf": 3.25, "omf": 3.5, "portal": 3.5}[system]
    ct = 0.0853 if system in ("omf", "portal") else 0.0488
    t = ct * height_m**0.75
    cs = min(sds / r, sd1 / (t * r))
    cs = max(cs, 0.044 * sds, 0.01)
    return {"S": s, "Fa": fa, "Fv": fv, "SDS": sds, "SD1": sd1, "R": r, "T": t, "Cs": cs}


# ====================================================================== connections
@dataclass
class ShearTab:
    bolt: int
    rows: int
    cols: int
    pitch: float
    edge: float
    thickness: float
    weld: float
    vu: float
    ratio: float

    @property
    def height(self) -> float:
        return (self.rows - 1) * self.pitch + 2 * self.edge


def design_shear_tab(vu: float, beam: Profile, fy: float, fu: float, bolt_d: int | None, clear_h: float) -> ShearTab:
    for d in ([bolt_d] if bolt_d else [20, 22, 24]):
        b = BOLTS[d]
        for cols in (1, 2):
            n_req = max(2, math.ceil(vu / b.slip_kn / 0.95))
            rows = max(2, math.ceil(n_req / cols))
            height = (rows - 1) * b.pitch + 2 * b.edge
            if height <= clear_h or (d == 24 and cols == 2) or bolt_d:
                rows_fit = max(2, int((clear_h - 2 * b.edge) // b.pitch) + 1)
                rows = min(rows, rows_fit) if height > clear_h else rows
                n = rows * cols
                t_bear = (vu / n) * 1000 / (0.75 * 2.4 * d * fu)
                t_shear = vu * 1000 / (PHI_V * 0.6 * fy * ((rows - 1) * b.pitch + 2 * b.edge))
                t = plate_thickness(max(9.0, t_bear, t_shear, beam.tw))
                w = max(6.0, math.ceil(0.625 * t))
                weld_cap = 0.75 * 0.6 * FEXX * 0.707 * w * height * 2 / 1000
                ratio = max(vu / (n * b.slip_kn), vu / weld_cap)
                return ShearTab(d, rows, cols, b.pitch, b.edge, t, w, vu, ratio)
    raise AssertionError("unreachable")


@dataclass
class EndPlate:
    bolt: int
    gauge: float
    pf: float
    thickness: float
    width: float
    extension: float
    inner_rows: int
    mu: float
    vu: float
    ratio: float
    stiffener_t: float


def design_end_plate(mu: float, vu: float, beam: Profile, fy: float, bolt_d: int | None, depth: float | None = None) -> EndPlate:
    """Extended unstiffened end plate (AISC DG4 4E yield-line)."""
    h = depth or beam.h
    best = None
    for d in ([bolt_d] if bolt_d else [20, 22, 24, 27]):
        b = BOLTS[d]
        pf = max(b.d * 1.5 + 10, 45.0)
        g = max(b.gauge, beam.tw + 2 * (b.across_flats / 2 + 15))
        bp = max(beam.b + 30, g + 2 * b.edge)
        ho = h - beam.tf / 2 + pf
        h1 = h - 1.5 * beam.tf - pf
        for inner_rows in (1, 2):
            lever = ho + h1 + (h1 - b.pitch if inner_rows == 2 else 0)
            t_bolt = abs(mu) * 1000 / (2 * lever)
            r_bolt = t_bolt / b.tension_kn
            s = 0.5 * math.sqrt(bp * g)
            pfe = min(pf, s)
            yp = bp / 2 * (h1 * (1 / pfe + 1 / s) + ho / pfe - 0.5) + 2 / g * h1 * (pfe + s)
            tp_req = math.sqrt(1.11 * abs(mu) * 1e6 / (PHI_B * fy * yp)) if mu else 12.0
            tp = plate_thickness(max(tp_req, b.d * 0.8, 16.0))
            n_total = 4 + 4 * inner_rows
            r_shear = vu / (n_total * b.slip_kn)
            ratio = max(r_bolt, r_shear)
            cand = EndPlate(d, g, pf, tp, bp, pf + b.edge, inner_rows, mu, vu, ratio, plate_thickness(max(beam.tf, 9)))
            if ratio <= 1.0 and tp <= 50:
                return cand
            if best is None or ratio < best.ratio:
                best = cand
    assert best is not None
    return best


@dataclass
class BasePlate:
    length: float  # along column depth
    width: float
    thickness: float
    anchor_d: int
    anchors_per_side: int
    anchor_edge: float
    anchor_len: float
    pu: float
    tu: float
    ratio: float


def design_base_plate(pu: float, tu: float, mu: float, col: Profile, fy: float, fc: float, fixed: bool) -> BasePlate:
    """Pu compression, Tu uplift, Mu moment (kN, kN·m)."""
    anchor_sizes = (24, 27, 30, 36)
    for d in anchor_sizes:
        edge = max(1.5 * d + 15, 50.0)
        n_side = 2 if not fixed or col.b < 300 else 3
        N = col.h + 2 * (edge + max(50.0, d * 2))
        B = col.b + 2 * edge
        a1_req = pu * 1000 / (0.65 * 0.85 * fc)
        while N * B < a1_req:
            N += 50
            B += 50
        m = (N - 0.95 * col.h) / 2
        n = (B - 0.8 * col.b) / 2
        lam_n = math.sqrt(col.h * col.b) / 4
        l = max(m, n, lam_n)
        tp_req = l * math.sqrt(2 * pu * 1000 / (0.9 * fy * B * N)) if pu > 0 else 16
        tu_anchor = max(tu, 0.0)
        if fixed and mu:
            lever = (col.h / 2 + edge + max(50.0, d * 2) - edge / 2) / 1000 * 2 * 0.85
            tu_anchor = max(tu_anchor, abs(mu) / lever - pu / 2 * 0.5)
        anchor = round_bar(d)
        cap = 0.75 * 0.75 * 400 * anchor.A / 1000  # SS275 rods, Fu = 400 MPa (conservative)
        n_tension = n_side if fixed else 4
        ratio = tu_anchor / (cap * n_tension) if tu_anchor > 0 else 0.0
        if fixed and mu:
            tp_req = max(tp_req, math.sqrt(4 * (tu_anchor / n_side) * 1000 * max(edge, 40) / (0.9 * fy * B / n_side)))
        tp = plate_thickness(max(tp_req, 20.0 if not fixed else 28.0))
        if ratio <= 1.0 or d == anchor_sizes[-1]:
            return BasePlate(N, B, tp, d, n_side, edge, max(600.0, 25 * d), pu, tu_anchor, ratio)
    raise AssertionError("unreachable")


@dataclass
class BraceEnd:
    bolt: int
    rows: int
    cols: int
    pitch: float
    edge: float
    gusset_t: float
    splice_t: float
    splice_h: float
    filler_t: float
    force: float
    ratio: float

    @property
    def splice_len_one_side(self) -> float:
        return 2 * self.edge + (self.cols - 1) * self.pitch


def design_brace_end(force: float, brace: Profile, fy: float, bolt_d: int | None) -> BraceEnd:
    splice_h = max(60.0, brace.h - 2 * brace.tf - 2 * brace.r - 10)
    for d in ([bolt_d] if bolt_d else [20, 22, 24]):
        b = BOLTS[d]
        rows = 2 if splice_h >= 2 * b.edge + b.gauge * 0.6 else 1
        n = max(rows * 2, math.ceil(force / (2 * b.slip_kn)))
        cols = max(2, math.ceil(n / rows))
        if cols <= 5 or d == 24 or bolt_d:
            t_sp = plate_thickness(max(9.0, force / 2 * 1000 / (PHI_T * fy * (splice_h - rows * b.hole))))
            lw = splice_h + 2 * (cols - 1) * b.pitch * math.tan(math.radians(30))
            t_g = plate_thickness(max(brace.tw, 9.0, force * 1000 / (PHI_T * fy * lw)))
            filler = max(0.0, (t_g - brace.tw) / 2)
            ratio = force / (rows * cols * 2 * b.slip_kn)
            return BraceEnd(d, rows, cols, b.pitch, b.edge, t_g, t_sp, splice_h, filler, force, ratio)
    raise AssertionError("unreachable")


@dataclass
class ColumnSplice:
    bolt: int
    flange_rows: int  # bolt rows each side of the joint (along column axis)
    web_rows: int
    outer_t: float
    inner_t: float
    web_t: float
    pitch: float
    edge: float


def design_column_splice(col: Profile, fy: float, bolt_d: int | None) -> ColumnSplice:
    d = bolt_d or (22 if col.h >= 300 else 20)
    b = BOLTS[d]
    f_flange = 0.5 * fy * col.b * col.tf / 1000
    n_fl = max(4, math.ceil(f_flange / (2 * b.slip_kn)))
    flange_rows = max(2, math.ceil(n_fl / 2))
    f_web = 0.5 * fy * (col.h - 2 * col.tf) * col.tw / 1000
    web_rows = max(2, math.ceil(f_web / (2 * b.slip_kn) / max(1, int((col.h - 2 * col.tf - 2 * col.r - 2 * b.edge) // b.pitch) + 1)))
    outer = plate_thickness(max(col.tf * 0.6, 9))
    inner = plate_thickness(max(col.tf * 0.6, 9))
    web = plate_thickness(max(col.tw * 0.7, 9))
    return ColumnSplice(d, flange_rows, web_rows, outer, inner, web, b.pitch, b.edge)


# ====================================================================== results
@dataclass
class DesignResult:
    spec: BuildingSpec
    checks: list[MemberCheck] = field(default_factory=list)
    profiles: dict[str, Profile] = field(default_factory=dict)
    forces: dict[str, float] = field(default_factory=dict)
    loads: dict[str, float] = field(default_factory=dict)
    seismic: dict[str, float] = field(default_factory=dict)
    story_shear: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    column_tiers: list[list[int]] = field(default_factory=list)
    systems: dict[str, str] = field(default_factory=dict)  # lateral system per direction
    braced_bays: dict[str, list[int]] = field(default_factory=dict)
    brace_type: str = ""

    def profile(self, key: str) -> Profile:
        return self.profiles[key]

    def add(self, check: MemberCheck) -> None:
        self.checks.append(check)

    @property
    def max_ratio(self) -> float:
        return max((c.ratio for c in self.checks), default=0.0)


def _secondary_dir(spec: BuildingSpec) -> str:
    if spec.secondary_direction in ("x", "y"):
        return spec.secondary_direction
    if spec.bracing == "none":
        return "x"  # X grid beams form the moment frames
    return "x" if max(spec.spans_x) >= max(spec.spans_y) else "y"


def infill_count(perp_span: float, max_spacing: float) -> int:
    return max(0, math.ceil(perp_span / max_spacing - 1e-6) - 1)


def column_tiers(spec: BuildingSpec) -> list[list[int]]:
    tiers: list[list[int]] = []
    current: list[int] = []
    length = 0.0
    for i, h in enumerate(spec.story_heights):
        if current and length + h > spec.max_piece_length:
            tiers.append(current)
            current, length = [], 0.0
        current.append(i)
        length += h
    if current:
        tiers.append(current)
    return tiers


# ====================================================================== braced frame
def design_braced_frame(spec: BuildingSpec) -> DesignResult:
    res = DesignResult(spec)
    grade = steel(spec.steel_grade)
    fy = grade.fy
    sec_dir = _secondary_dir(spec)
    res.forces["secondary_dir_x"] = 1.0 if sec_dir == "x" else 0.0
    spans_sec = spec.spans_x if sec_dir == "x" else spec.spans_y  # secondary beams span these
    spans_perp = spec.spans_y if sec_dir == "x" else spec.spans_x  # girders span these
    n_st = spec.n_stories
    LL, DL = spec.floor_live_load, spec.dead_load
    roof_ll = max(spec.roof_live_load, spec.snow_load)
    res.loads = {"DL": DL, "LL": LL, "roof_DL": spec.roof_dl, "roof_LL": roof_ll}

    def level_loads(is_roof: bool) -> tuple[float, float]:
        return (spec.roof_dl, roof_ll) if is_roof else (DL, LL)

    for is_roof in (False, True):
        tag = "roof" if is_roof else "floor"
        if n_st == 1 and not is_roof:
            continue
        d, l = level_loads(is_roof)
        max_perp = max(spans_perp)
        n_inf = infill_count(max_perp, spec.secondary_beam_spacing)
        spacing = max_perp / (n_inf + 1)
        L = max(spans_sec)
        beam = SimpleBeam(
            L,
            (1.2 * d + 1.6 * l) * spacing / 1000,
            l * spacing / 1000,
            (d + l) * spacing / 1000,
        )
        pref = spec.beam_profile
        prof = select(beam_family(), lambda p: check_simple_beam(beam, p, fy)[0] <= 1.0, min_h=200, preferred=pref)
        ratio, gov, mu, vu = check_simple_beam(beam, prof, fy)
        res.profiles[f"beam_{tag}"] = prof
        res.forces[f"beam_{tag}_vu"] = vu
        res.add(MemberCheck(f"작은보({tag})", "beam", prof.name, L, f"Mu={mu:.0f} kN·m, Vu={vu:.0f} kN",
                            f"φMn={flexure_capacity(prof, fy):.0f}, φVn={shear_capacity(prof, fy):.0f}", ratio, gov))
        # girders carry infill reactions as point loads
        Lg = max_perp
        n_inf_g = infill_count(Lg, spec.secondary_beam_spacing)
        sp = Lg / (n_inf_g + 1)
        trib_beam = max(spans_sec)  # two half-spans of secondary beams
        r_f = (1.2 * d + 1.6 * l) * sp / 1000 * trib_beam / 1000 + 1.2 * prof.weight * 9.81 / 1000 * trib_beam / 1000
        r_l = l * sp / 1000 * trib_beam / 1000
        r_s = (d + l) * sp / 1000 * trib_beam / 1000
        pts = [sp * (k + 1) for k in range(n_inf_g)]
        girder = SimpleBeam(Lg, 0.0, 0.0, 0.0, [(a, r_f) for a in pts], [(a, r_l) for a in pts], [(a, r_s) for a in pts])
        if not pts:  # no infill: girder takes half-bay strip directly
            w = trib_beam / 2 / 1000
            girder = SimpleBeam(Lg, (1.2 * d + 1.6 * l) * w * 2, l * w * 2, (d + l) * w * 2)
        gprof = select(
            beam_family(),
            lambda p: check_simple_beam(girder, p, fy)[0] <= 1.0 and p.h >= prof.h,
            min_h=max(250, prof.h),
            preferred=spec.girder_profile,
        )
        ratio, gov, mu, vu = check_simple_beam(girder, gprof, fy)
        res.profiles[f"girder_{tag}"] = gprof
        res.forces[f"girder_{tag}_vu"] = vu
        res.add(MemberCheck(f"큰보({tag})", "girder", gprof.name, Lg, f"Mu={mu:.0f} kN·m, Vu={vu:.0f} kN",
                            f"φMn={flexure_capacity(gprof, fy):.0f}, φVn={shear_capacity(gprof, fy):.0f}", ratio, gov))
        # grid-line beams parallel to the secondaries: half-spacing strip
        strip = sp / 2
        edge = SimpleBeam(L, (1.2 * d + 1.6 * l) * strip / 1000 * 2, l * strip / 1000 * 2, (d + l) * strip / 1000 * 2)
        eprof = select(beam_family(), lambda p: check_simple_beam(edge, p, fy)[0] <= 1.0, min_h=max(250, prof.h - 100),
                       preferred=spec.girder_profile)
        ratio, gov, mu, vu = check_simple_beam(edge, eprof, fy)
        res.profiles[f"gridbeam_{tag}"] = eprof
        res.forces[f"gridbeam_{tag}_vu"] = vu
        res.add(MemberCheck(f"기둥열 보({tag})", "girder", eprof.name, L, f"Mu={mu:.0f} kN·m, Vu={vu:.0f} kN",
                            f"φMn={flexure_capacity(eprof, fy):.0f}", ratio, gov))

    # ------------------------------------------------------------ lateral
    height = spec.total_height / 1000
    area = spec.length_x * spec.length_y / 1e6
    system = "omf" if spec.bracing == "none" else "ocbf"
    sei = seismic_cs(spec, height, system)
    res.seismic = sei
    weights = []
    elev = []
    z = 0.0
    for i, h in enumerate(spec.story_heights):
        z += h / 1000
        is_roof = i == n_st - 1
        d, l = level_loads(is_roof)
        storage = 0.25 * l if spec.usage in ("warehouse", "factory") else 0.0
        weights.append((d + 0.5 + storage) * area)  # +0.5 kPa façade/steel allowance
        elev.append(z)
    v_eq = sei["Cs"] * sum(weights)
    wh = sum(w * h for w, h in zip(weights, elev))
    f_eq = [v_eq * w * h / wh for w, h in zip(weights, elev)]
    width_max = max(spec.length_x, spec.length_y) / 1000
    f_wind = []
    for i, h in enumerate(spec.story_heights):
        above = spec.story_heights[i + 1] / 2 if i + 1 < n_st else 1000.0
        f_wind.append(spec.wind_pressure * width_max * (h / 2 + above) / 1000)
    shear = []
    for i in range(n_st):
        shear.append(max(1.3 * sum(f_wind[i:]), 1.0 * sum(f_eq[i:])))
    res.story_shear = shear
    res.loads.update({"V_base_eq": v_eq, "V_base_wind": 1.3 * sum(f_wind), "W_seismic": sum(weights)})

    # ------------------------------------------------------------ braces
    btype = spec.bracing if spec.bracing != "none" else "v"
    res.brace_type = btype
    res.systems = {"x": "omf" if spec.bracing == "none" else f"ocbf-{btype}", "y": f"ocbf-{btype}"}
    if spec.bracing == "none":
        res.notes.append("X방향 모멘트골조(H형강 강축), Y방향은 H형강 기둥 약축이므로 역V형 가새골조로 계획")
    dir_spans = {"x": spec.spans_x, "y": spec.spans_y} if spec.bracing != "none" else {"y": spec.spans_y}
    bay_opts = {k: bay_options(len(v), braced_bay_indices(len(v), spec.braced_bays, n_st)) for k, v in dir_spans.items()}
    fam = brace_family()

    def brace_demand(chosen: dict[str, list[int]]) -> list[tuple[float, float]]:
        out = []
        for i, h in enumerate(spec.story_heights):
            worst, kl_max = 0.0, 0.0
            for key, spans in dir_spans.items():
                bays = chosen[key]
                bay = min(spans[b] for b in bays)
                v_bay = shear[i] * 1.1 / (2 * len(bays))
                horiz = bay / 2 if btype == "v" else bay
                length = math.hypot(horiz, h)
                cos = horiz / length
                per = v_bay / (2 * cos) if btype in ("v", "x") else v_bay / cos
                kl_max = max(kl_max, length / 2 if btype == "x" else length)
                worst = max(worst, per)
            out.append((worst, kl_max))
        return out

    # more braced bays (outer bays first) until the heaviest brace section suffices
    levels = max(len(o) for o in bay_opts.values())
    for level in range(levels):
        chosen = {k: o[min(level, len(o) - 1)] for k, o in bay_opts.items()}
        demand = brace_demand(chosen)
        if all(any(w / compression_capacity(p, fy, kl, kl) <= 1.0 for p in fam) for w, kl in demand):
            break
    res.braced_bays.update(chosen)
    for key, bays in chosen.items():
        if len(bays) > len(bay_opts[key][0]):
            res.notes.append(f"{key.upper()}방향 가새 구면을 {len(bays)}개 칸으로 늘림 (가새 축력 제한)")
    for i, (worst, kl) in enumerate(demand):
        res.forces[f"brace_len_{i}"] = kl
        bprof = select(fam, lambda p: worst / compression_capacity(p, fy, kl, kl) <= 1.0, preferred=spec.brace_profile)
        cap = compression_capacity(bprof, fy, kl, kl)
        res.profiles[f"brace_{i}"] = bprof
        res.forces[f"brace_{i}"] = worst
        res.add(MemberCheck(f"가새 {i+1}층", "brace", bprof.name, kl, f"Pu={worst:.0f} kN", f"φPn={cap:.0f} kN",
                            worst / cap, "압축좌굴"))

    # ------------------------------------------------------------ columns
    tiers = column_tiers(spec)
    res.column_tiers = tiers
    mom_cols: dict[int, float] = {}
    mf_col: Profile | None = None
    if spec.bracing == "none":
        mom_cols = _moment_frame(spec, res, fy, shear)
        mf_col = res.profiles.pop("mf_column")
    nx, ny = len(spec.spans_x), len(spec.spans_y)
    trib_x = [((spec.spans_x[i - 1] if i > 0 else 0) + (spec.spans_x[i] if i < nx else 0)) / 2 for i in range(nx + 1)]
    trib_y = [((spec.spans_y[j - 1] if j > 0 else 0) + (spec.spans_y[j] if j < ny else 0)) / 2 for j in range(ny + 1)]
    for cat in ("corner", "edge", "interior"):
        areas = []
        for i in range(nx + 1):
            for j in range(ny + 1):
                on_x_edge = i in (0, nx)
                on_y_edge = j in (0, ny)
                c = "corner" if on_x_edge and on_y_edge else "edge" if on_x_edge or on_y_edge else "interior"
                if c == cat:
                    areas.append(trib_x[i] * trib_y[j] / 1e6)
        if not areas:
            continue
        a_trib = max(areas)
        for t, stories in enumerate(tiers):
            bottom = stories[0]
            pu = 0.0
            for s in range(bottom, n_st):
                d, l = level_loads(s == n_st - 1)
                facade = 1.0 * (trib_x[0] / 1000 + trib_y[0] / 1000) if cat != "interior" else 0.0
                pu += (1.2 * (d + 0.6) + 1.6 * l) * a_trib + 1.2 * facade * spec.story_heights[s] / 1000
            if cat != "interior":
                # overturning of the braced bays: 1.2D + 1.0L + 1.0E (approx.)
                ot = sum(shear[k] * spec.story_heights[k] / 1000 for k in range(bottom, n_st))
                p_ot = 0.0
                for key_d, spans_d in dir_spans.items():
                    bays_d = res.braced_bays[key_d]
                    p_ot = max(p_ot, ot * 1.1 / (2 * len(bays_d) * min(spans_d[b] for b in bays_d) / 1000))
                p_seis = 0.0
                for s in range(bottom, n_st):
                    d, l = level_loads(s == n_st - 1)
                    p_seis += (1.2 * (d + 0.6) + 1.0 * l) * a_trib
                pu = max(pu, p_seis + p_ot)
            mu = mom_cols.get(t, 0.0) if cat != "corner" else mom_cols.get(t, 0.0) * 0.8
            klx = max(spec.story_heights[s] for s in stories) * (1.2 if spec.bracing == "none" else 1.0)
            kly = max(spec.story_heights[s] for s in stories)

            def ok(p: Profile, pu=pu, mu=mu, klx=klx, kly=kly) -> bool:
                pc = compression_capacity(p, fy, klx, kly)
                mc = flexure_capacity(p, fy, kly)
                return interaction(pu * 1.05, pc, mu, mc) <= 1.0

            family = column_family()
            if mf_col is not None:
                family = [p for p in family if p.Ix >= mf_col.Ix * 0.999] or family
            prof = select(family, ok, preferred=spec.column_profile)
            pc = compression_capacity(prof, fy, klx, kly)
            mc = flexure_capacity(prof, fy, kly)
            ratio = interaction(pu * 1.05, pc, mu, mc)
            res.profiles[f"column_{cat}_{t}"] = prof
            res.forces[f"column_{cat}_{t}_pu"] = pu
            label = f"{stories[0]+1}층" if len(stories) == 1 else f"{stories[0]+1}~{stories[-1]+1}층"
            cat_ko = {"corner": "모서리", "edge": "외곽", "interior": "내부"}[cat]
            res.add(MemberCheck(f"기둥({cat_ko}) {label}", "column", prof.name, kly,
                                f"Pu={pu:.0f} kN" + (f", Mu={mu:.0f} kN·m" if mu else ""),
                                f"φPn={pc:.0f} kN" + (f", φMn={mc:.0f}" if mu else ""), ratio, "축력+휨" if mu else "압축좌굴"))
    # keep upper tiers no heavier than lower tiers and columns >= beams in width
    for cat in ("corner", "edge", "interior"):
        for t in range(len(tiers) - 1, 0, -1):
            lo, hi = res.profiles.get(f"column_{cat}_{t-1}"), res.profiles.get(f"column_{cat}_{t}")
            if lo and hi and hi.weight > lo.weight:
                res.profiles[f"column_{cat}_{t-1}"] = hi
    _harmonize_tiers(res, tiers)
    return res


def _harmonize_tiers(res: DesignResult, tiers: list[list[int]]) -> None:
    """Adjacent column tiers differ by at most 60 mm in depth so splices only need thin fillers."""
    for cat in ("corner", "edge", "interior"):
        for t in range(1, len(tiers)):
            lo, hi = res.profiles.get(f"column_{cat}_{t-1}"), res.profiles.get(f"column_{cat}_{t}")
            if not lo or not hi or lo.h - hi.h <= 60 and hi.b <= lo.b:
                continue
            cands = [p for p in column_family() if lo.h - 60 <= p.h <= lo.h and p.b <= lo.b and p.weight >= hi.weight]
            new = min(cands, key=lambda p: p.weight) if cands else lo
            res.profiles[f"column_{cat}_{t}"] = new
            res.notes.append(f"column_{cat}_{t}: 이음부 단차 제한(≤60mm)으로 {hi.name} → {new.name}")


def braced_bay_indices(n: int, mode: str = "auto", stories: int = 1) -> list[int]:
    if n <= 0:
        return []
    if mode == "all":
        return list(range(n))
    if mode == "ends":
        return sorted({0, n - 1})
    if mode == "center":
        return [n // 2] if n % 2 else [n // 2 - 1, n // 2]
    if stories >= 5 and n >= 3:
        return sorted({0, n // 2, n - 1}) if n % 2 else sorted({0, n - 1})
    if n % 2 == 1:
        return [n // 2]
    return [n // 2 - 1, n // 2] if n >= 4 else [0, n - 1] if n == 2 else [n // 2]


def portal_bay_options(n: int) -> list[list[int]]:
    """Braced-bay layouts for portal sheds, from the default (end bays) to every bay."""
    return bay_options(n, braced_bay_indices(n, "ends" if n >= 4 else "auto"))


def bay_options(n: int, first: list[int]) -> list[list[int]]:
    """Braced-bay layouts growing from ``first`` by symmetric pairs of further bays (outer bays first)."""
    options = [list(first)]
    chosen = set(first)
    order = sorted(range(n), key=lambda b: (min(b, n - 1 - b), b))  # outer bays first
    for b in order:
        if b in chosen:
            continue
        mirror = n - 1 - b
        chosen |= {b, mirror}
        options.append(sorted(chosen))
    return options


def _moment_frame(spec: BuildingSpec, res: DesignResult, fy: float, shear: list[float]) -> dict[int, float]:
    """Analyse one interior X-direction moment frame; size X grid beams and return column moments per tier."""
    E = E_STEEL * 1000  # kN/m^2
    nx, n_st = len(spec.spans_x), spec.n_stories
    n_frames = len(spec.spans_y) + 1
    trib = max(spec.spans_y) / 1000
    beam_floor = res.profiles.get("gridbeam_floor") or res.profiles["gridbeam_roof"]
    beam_roof = res.profiles["gridbeam_roof"]
    col = max((p for k, p in res.profiles.items() if k.startswith("column")), key=lambda p: p.weight, default=None)
    col = col or find_h("H-400x400")
    tier_of = {s: t for t, st in enumerate(column_tiers(spec)) for s in st}
    for _ in range(20):
        f = Frame2D()
        xs = [0.0]
        for s in spec.spans_x:
            xs.append(xs[-1] + s / 1000)
        zs = [0.0]
        for h in spec.story_heights:
            zs.append(zs[-1] + h / 1000)
        node = {}
        for i, x in enumerate(xs):
            for k, z in enumerate(zs):
                node[i, k] = f.node(x, z)
            f.support(node[i, 0], True, True, spec.base == "fixed")
        col_el, beam_el = {}, {}
        for i in range(nx + 1):
            for k in range(n_st):
                col_el[i, k] = f.element(node[i, k], node[i, k + 1], E, col.A / 1e6, col.Ix / 1e12)
        for k in range(1, n_st + 1):
            bp = beam_roof if k == n_st else beam_floor
            for i in range(nx):
                beam_el[i, k] = f.element(node[i, k], node[i + 1, k], E, bp.A / 1e6, bp.Ix / 1e12)
        gravity_d, gravity_l, lateral = LoadCase(), LoadCase(), LoadCase()
        for (i, k), e in beam_el.items():
            is_roof = k == n_st
            d, l = (spec.roof_dl, max(spec.roof_live_load, spec.snow_load)) if is_roof else (spec.dead_load, spec.floor_live_load)
            strip = 1.5  # m: grid beam strip; girders deliver the rest to the columns as nodal loads
            gravity_d.element[e] = (0.0, -(d * strip + 0.6))
            gravity_l.element[e] = (0.0, -l * strip)
        for i in range(nx + 1):
            for k in range(1, n_st + 1):
                is_roof = k == n_st
                d, l = (spec.roof_dl, max(spec.roof_live_load, spec.snow_load)) if is_roof else (spec.dead_load, spec.floor_live_load)
                trib_x = ((spec.spans_x[i - 1] if i > 0 else 0) + (spec.spans_x[i] if i < nx else 0)) / 2000
                gravity_d.nodal[node[i, k]] = (0.0, -d * trib_x * trib * 0.8, 0.0)
                gravity_l.nodal[node[i, k]] = (0.0, -l * trib_x * trib * 0.8, 0.0)
        for k in range(1, n_st + 1):
            fk = (shear[k - 1] - (shear[k] if k < n_st else 0.0)) / n_frames * 1.1
            lateral.nodal[node[0, k]] = (fk, 0.0, 0.0)
        _, rd = f.solve(gravity_d)
        _, rl = f.solve(gravity_l)
        u_w, rw = f.solve(lateral)
        combos = [
            combine([(1.2, rd), (1.6, rl)]),
            combine([(1.2, rd), (1.0, rl), (1.0, rw)]),
            combine([(1.2, rd), (1.0, rl), (-1.0, rw)]),
            combine([(0.9, rd), (1.0, rw)]),
        ]
        ok = True
        mu_b = {"floor": 0.0, "roof": 0.0}
        vu_b = {"floor": 0.0, "roof": 0.0}
        for (i, k), e in beam_el.items():
            tag = "roof" if k == n_st else "floor"
            mu_b[tag] = max(mu_b[tag], max(c[e].max_abs_m for c in combos))
            vu_b[tag] = max(vu_b[tag], max(c[e].max_abs_v for c in combos))
        mu_c: dict[int, float] = {}
        for (i, k), e in col_el.items():
            t = tier_of[k]
            mu_c[t] = max(mu_c.get(t, 0.0), max(c[e].max_abs_m for c in combos))
        # drift under service wind (lateral/1.3)
        drift_ratio = 0.0
        for k in range(1, n_st + 1):
            dx = abs(u_w[3 * node[0, k]] - u_w[3 * node[0, k - 1]]) / 1.3
            drift_ratio = max(drift_ratio, dx / (spec.story_heights[k - 1] / 1000) * 400)
        for tag in ("floor", "roof"):
            prof = beam_roof if tag == "roof" else beam_floor
            r = max(mu_b[tag] / flexure_capacity(prof, fy, 0), vu_b[tag] / shear_capacity(prof, fy))
            if r > 1.0 or drift_ratio > 1.0:
                ok = False
                nxt = [p for p in beam_family() if p.weight > prof.weight and p.h >= prof.h]
                if nxt:
                    new = min(nxt, key=lambda p: p.weight)
                    if tag == "roof":
                        beam_roof = new
                    else:
                        beam_floor = new
        if drift_ratio > 1.0:
            nxt = sorted((p for p in column_family() if p.Ix > col.Ix * 1.05), key=lambda p: p.weight)
            if nxt:
                col = nxt[0]
        if ok:
            break
    res.profiles["gridbeam_floor"] = beam_floor
    res.profiles["gridbeam_roof"] = beam_roof
    res.forces["mf_mu_floor"], res.forces["mf_mu_roof"] = mu_b["floor"], mu_b["roof"]
    res.forces["mf_vu_floor"], res.forces["mf_vu_roof"] = vu_b["floor"], vu_b["roof"]
    res.forces["drift_ratio"] = drift_ratio
    res.profiles["mf_column"] = col
    for tag, prof in (("floor", beam_floor), ("roof", beam_roof)):
        cap = flexure_capacity(prof, fy, 0)
        res.add(MemberCheck(f"모멘트골조 보({tag})", "girder", prof.name, max(spec.spans_x), f"Mu={mu_b[tag]:.0f} kN·m",
                            f"φMn={cap:.0f} kN·m", mu_b[tag] / cap, "골조해석 휨"))
    res.add(MemberCheck("층간변위(풍하중)", "drift", "-", 0, f"{drift_ratio/400*100:.3f} %", "1/400", drift_ratio, "사용성"))
    if spec.base != "fixed":
        res.notes.append("모멘트골조이므로 주각을 고정(fixed)으로 변경 권장 — 현재 핀 주각으로 해석")
    return mu_c


# ====================================================================== portal frame
def portal_geometry(spec: BuildingSpec, rafter: Profile) -> dict[str, float]:
    span = spec.length_y
    theta = math.atan(spec.roof_slope)
    rise = span / 2 * spec.roof_slope
    knee_z = spec.eave_height - rafter.h / 2 / math.cos(theta)
    return {"span": span, "theta": theta, "rise": rise, "knee_z": knee_z, "apex_z": knee_z + rise}


def design_portal_frame(spec: BuildingSpec) -> DesignResult:
    res = DesignResult(spec)
    grade = steel(spec.steel_grade)
    fy, fu = grade.fy, grade.fu
    span = spec.length_y
    theta = math.atan(spec.roof_slope)
    bay = max(spec.spans_x) / 1000
    roof_ll = max(spec.roof_live_load, spec.snow_load)
    res.loads = {"roof_DL": spec.roof_dl, "roof_LL": spec.roof_live_load, "snow": spec.snow_load, "wind": spec.wind_pressure}
    y_cols = [0.0]
    for s in spec.spans_y:
        y_cols.append(y_cols[-1] + s)

    # ------------------------------------------------------------ purlins
    slope_len = span / 2 / math.cos(theta)
    n_purl = max(2, math.ceil(slope_len / spec.purlin_spacing) + 1)
    p_sp = slope_len / (n_purl - 1) / 1000
    w_d = (spec.roof_dl * 0.6) * p_sp  # cladding share (purlins excluded)
    w_l = roof_ll * p_sp * math.cos(theta) ** 2
    w_up = 0.7 * spec.wind_pressure * p_sp
    purlin_beam = SimpleBeam(bay * 1000, 1.2 * w_d + 1.6 * w_l, w_l, w_d + w_l)

    def purlin_ok(p: Profile) -> bool:
        r, *_ = check_simple_beam(purlin_beam, p, fy)
        m_up = (1.3 * w_up - 0.9 * w_d) * bay**2 / 8
        r_up = m_up / flexure_capacity(p, fy, bay * 1000 / 2) if m_up > 0 else 0
        return r <= 1.0 and r_up <= 1.0

    purl = select([p for p in beam_family() if p.h <= 300], purlin_ok, min_h=150, preferred=spec.purlin_profile)
    r, gov, mu, vu = check_simple_beam(purlin_beam, purl, fy)
    res.profiles["purlin"] = purl
    res.forces["purlin_spacing"] = p_sp * 1000
    res.forces["purlin_count"] = n_purl
    res.add(MemberCheck("중도리", "purlin", purl.name, bay * 1000, f"Mu={mu:.1f} kN·m", f"φMn={flexure_capacity(purl, fy):.1f}", r, gov))

    # ------------------------------------------------------------ girts
    girt_w = spec.wind_pressure * spec.girt_spacing / 1000
    girt_beam = SimpleBeam(bay * 1000, 1.3 * girt_w, girt_w, girt_w)
    girt = select([p for p in beam_family() if p.h <= 250], lambda p: check_simple_beam(girt_beam, p, fy, False)[0] <= 1.0
                  and (1.3 * girt_w * bay**2 / 8) / flexure_capacity(p, fy, bay * 500) <= 1.0, min_h=150)
    r, gov, mu, vu = check_simple_beam(girt_beam, girt, fy, False)
    res.profiles["girt"] = girt
    res.add(MemberCheck("띠장(벽 거트)", "girt", girt.name, bay * 1000, f"Mu={mu:.1f} kN·m", f"φMn={flexure_capacity(girt, fy, bay*500):.1f}", r, gov))

    # ------------------------------------------------------------ main frame (iterative)
    rafter = find_h(spec.rafter_profile) if spec.rafter_profile else find_h("H-400x200")
    column = find_h(spec.column_profile) if spec.column_profile else find_h("H-400x200")
    E = E_STEEL * 1000
    sei = seismic_cs(spec, spec.total_height / 1000, "portal")
    res.seismic = sei
    for _ in range(120):
        g = portal_geometry(spec, rafter)
        f = Frame2D()
        base = [f.node(y / 1000, 0.0) for y in y_cols]
        tops = []
        for y in y_cols:
            dist = min(y, span - y)
            tops.append(f.node(y / 1000, (g["knee_z"] + dist * spec.roof_slope) / 1000))
        fixed = spec.base == "fixed"
        for b in base:
            f.support(b, True, True, fixed)
        at_apex = [t for t, y in zip(tops, y_cols) if abs(y - span / 2) < 1.0]
        apex = at_apex[0] if at_apex else f.node(span / 2000, g["apex_z"] / 1000)
        cols = [f.element(base[k], tops[k], E, column.A / 1e6, column.Ix / 1e12, hinge_j=(0 < k < len(y_cols) - 1)) for k in range(len(y_cols))]
        chain = sorted(set(tops + [apex]), key=lambda n: f.nodes[n][0])
        rafters = [f.element(a, b, E, rafter.A / 1e6, rafter.Ix / 1e12) for a, b in zip(chain, chain[1:])]
        trib = bay
        dead, live, wind_l, wind_r, quake = LoadCase(), LoadCase(), LoadCase(), LoadCase(), LoadCase()
        sw = (rafter.weight + purl.weight * n_purl * 2 / (span / 1000) * 1.0) * 9.81 / 1000
        for e in rafters:
            dead.element[e] = (0.0, -(spec.roof_dl * trib + sw))
            live.element[e] = (0.0, -roof_ll * trib * math.cos(theta))
            wind_l.element[e] = (0.0, 0.6 * spec.wind_pressure * trib)
            wind_r.element[e] = (0.0, 0.6 * spec.wind_pressure * trib)
        pw = spec.wind_pressure * trib
        wind_l.element[cols[0]] = (0.6 * pw, 0.0)
        wind_l.element[cols[-1]] = (0.4 * pw, 0.0)
        wind_r.element[cols[-1]] = (-0.6 * pw, 0.0)
        wind_r.element[cols[0]] = (-0.4 * pw, 0.0)
        w_frame = (spec.roof_dl + 0.3) * trib * span / 1000
        quake.nodal[tops[0]] = (sei["Cs"] * w_frame / 2, 0.0, 0.0)
        quake.nodal[tops[-1]] = (sei["Cs"] * w_frame / 2, 0.0, 0.0)
        _, rd = f.solve(dead)
        _, rl = f.solve(live)
        u_wl, rwl = f.solve(wind_l)
        _, rwr = f.solve(wind_r)
        _, re_ = f.solve(quake)
        combos = {
            "1.4D": combine([(1.4, rd)]),
            "1.2D+1.6Lr": combine([(1.2, rd), (1.6, rl)]),
            "1.2D+0.5Lr+1.3W(좌)": combine([(1.2, rd), (0.5, rl), (1.3, rwl)]),
            "1.2D+0.5Lr+1.3W(우)": combine([(1.2, rd), (0.5, rl), (1.3, rwr)]),
            "0.9D+1.3W(좌)": combine([(0.9, rd), (1.3, rwl)]),
            "1.2D+1.0E+0.2S": combine([(1.2, rd), (1.0, re_), (0.2, rl)]),
        }
        # rafter check: sagging (top flange braced by purlins) / hogging (fly braces @ 2 purlins)
        r_raft, r_col = 0.0, 0.0
        raft_detail, col_detail = "", ""
        mu_knee = vu_knee = mu_apex = 0.0
        haunch_len = span / 10
        for name, c in combos.items():
            for e in rafters:
                elen = f._geom(f.elements[e])[0] * 1000
                for k in range(11):
                    m, n = c[e].M[k], c[e].N[k]
                    lb = p_sp * 1000 if m > 0 else 2 * p_sp * 1000
                    mc = flexure_capacity(rafter, fy, lb)
                    x_from_knee = None
                    if e == rafters[0]:
                        x_from_knee = elen * k / 10
                    elif e == rafters[-1]:
                        x_from_knee = elen * (10 - k) / 10
                    if x_from_knee is not None and x_from_knee < haunch_len:
                        mc *= 1 + 0.9 * (1 - x_from_knee / haunch_len)  # haunched depth
                    pc = compression_capacity(rafter, fy, f._geom(f.elements[e])[0] * 1000, lb)
                    ratio = interaction(min(n, 0.0), pc, m, mc)
                    if ratio > r_raft:
                        r_raft, raft_detail = ratio, f"{name}: Mu={abs(m):.0f} kN·m, Nu={abs(n):.0f} kN"
            e0, e_last = rafters[0], rafters[-1]
            mu_knee = max(mu_knee, abs(c[e0].M[0]), abs(c[e_last].M[-1]))
            vu_knee = max(vu_knee, abs(c[e0].V[0]), abs(c[e_last].V[-1]))
            mid = len(rafters) // 2
            mu_apex = max(mu_apex, abs(c[rafters[mid - 1]].M[-1]), abs(c[rafters[mid]].M[0]))
            for e in cols:
                hcol = f._geom(f.elements[e])[0] * 1000
                klx = hcol * (2.0 if not fixed else 1.2)
                kly = min(hcol, 2 * spec.girt_spacing)
                pc = compression_capacity(column, fy, klx, kly)
                mc = flexure_capacity(column, fy, kly)
                for k in range(11):
                    ratio = interaction(min(c[e].N[k], 0.0), pc, c[e].M[k], mc)
                    if ratio > r_col:
                        r_col, col_detail = ratio, f"{name}: Mu={abs(c[e].M[k]):.0f} kN·m, Nu={abs(c[e].N[k]):.0f} kN"
        # haunch doubles the depth at the knee: knee moment checked on 2h section
        drift = abs(u_wl[3 * tops[0]]) / 1.3 / (g["knee_z"] / 1000) * 150
        changed = False
        if r_raft > 1.0 or drift > 1.0:
            nxt = [p for p in beam_family() if p.weight > rafter.weight]
            if nxt and not spec.rafter_profile:
                rafter = min(nxt, key=lambda p: p.weight)
                changed = True
        if r_col > 1.0 or drift > 1.0:
            nxt = [p for p in beam_family() if p.weight > column.weight and p.h >= rafter.h]
            if nxt and not spec.column_profile:
                column = min(nxt, key=lambda p: p.weight)
                changed = True
        if column.h < rafter.h and not spec.column_profile:
            column = min((p for p in beam_family() if p.h >= rafter.h), key=lambda p: p.weight)
            changed = True
        if not changed:
            break
    res.profiles["rafter"] = rafter
    res.profiles["column"] = column
    res.forces.update({"mu_knee": mu_knee, "vu_knee": vu_knee, "mu_apex": mu_apex, "drift_ratio": drift})
    res.add(MemberCheck("라프터", "rafter", rafter.name, slope_len, raft_detail, "H1-1 상호작용", r_raft, "축력+휨(LTB)"))
    res.add(MemberCheck("기둥", "column", column.name, spec.eave_height, col_detail, "H1-1 상호작용", r_col, "축력+휨"))
    res.add(MemberCheck("처마 수평변위(풍)", "drift", "-", spec.eave_height, f"H/{150/max(drift,1e-6):.0f}" if drift else "-", "H/150", drift, "사용성"))
    res.notes.append("라프터 하부플랜지 횡지지(플라이브레이스)는 중도리 2개소마다 1개소 설치 가정 — Tekla에서 앵글 상세 추가")

    # ------------------------------------------------------------ bracing rods, eave strut, wind columns
    a_gable = span / 1000 * (spec.eave_height / 1000 + g["rise"] / 2000)
    f_long = max(1.3 * spec.wind_pressure * a_gable * 0.5, sei["Cs"] * (spec.roof_dl + 0.3) * span * spec.length_x / 1e6 * 0.5)
    def rod_for(t: float) -> Profile:
        for d in ROUND_BARS:
            if d >= 16 and tension_capacity(round_bar(d), fy, fu, threaded=True) >= t:
                return round_bar(d)
        return round_bar(ROUND_BARS[-1])

    # braced bays: start at the end bays and add bays until the largest rod suffices
    n_bx = len(spec.spans_x)
    rod_cap = tension_capacity(round_bar(ROUND_BARS[-1]), fy, fu, threaded=True)
    for bays in portal_bay_options(n_bx):
        horiz = min(spec.spans_x[b] for b in bays)
        wall_len = math.hypot(horiz, spec.eave_height)
        t_wall = f_long / len(bays) / (horiz / wall_len)
        roof_panels = max(1, round(slope_len / horiz))
        panel = slope_len / roof_panels
        roof_len = math.hypot(horiz, panel)
        t_roof = f_long / len(bays) / 2 / (horiz / roof_len)
        if max(t_wall, t_roof) <= rod_cap:
            break
    res.braced_bays["portal"] = list(bays)
    if len(bays) > len(portal_bay_options(n_bx)[0]):
        res.notes.append(f"종방향 수평력이 커서 가새 구간을 {len(bays)}개 칸으로 늘림")
    wall_rod, roof_rod = rod_for(t_wall), rod_for(t_roof)
    res.profiles["rod_wall"], res.profiles["rod_roof"] = wall_rod, roof_rod
    res.forces.update({"rod_wall_t": t_wall, "rod_roof_t": t_roof, "roof_panels": roof_panels})
    for label, rod, t in (("벽 가새(환봉)", wall_rod, t_wall), ("지붕 가새(환봉)", roof_rod, t_roof)):
        cap = tension_capacity(rod, fy, fu, threaded=True)
        res.add(MemberCheck(label, "rod", rod.name, wall_len if "벽" in label else roof_len, f"Tu={t:.0f} kN", f"φTn={cap:.0f} kN", t / cap, "인장(나사부)"))
    strut_len = max(spec.spans_x)
    strut = select(column_family(), lambda p: f_long / compression_capacity(p, fy, strut_len, strut_len) <= 1.0, min_h=150)
    res.profiles["eave_strut"] = strut
    res.add(MemberCheck("처마 스트럿", "strut", strut.name, strut_len, f"Pu={f_long:.0f} kN",
                        f"φPn={compression_capacity(strut, fy, strut_len, strut_len):.0f} kN", f_long / compression_capacity(strut, fy, strut_len, strut_len), "압축좌굴"))
    wc_h = spec.eave_height + g["rise"]
    wc_sp = min(6000.0, span / max(2, math.ceil(span / 6000)))
    wc_w = 1.3 * spec.wind_pressure * wc_sp / 1000
    wc = select([p for p in H_SECTIONS if p.h >= 200], lambda p: wc_w * (wc_h / 1000) ** 2 / 8 / flexure_capacity(p, fy, wc_h / 2) <= 1.0
                and 5 * (wc_w / 1.3) * wc_h**4 / (384 * E_STEEL * p.Ix) <= wc_h / 200)
    res.profiles["wind_column"] = wc
    res.forces["wind_column_spacing"] = wc_sp
    mwc = wc_w * (wc_h / 1000) ** 2 / 8
    res.add(MemberCheck("박공벽 샛기둥", "wind_column", wc.name, wc_h, f"Mu={mwc:.0f} kN·m", f"φMn={flexure_capacity(wc, fy, wc_h/2):.0f}",
                        mwc / flexure_capacity(wc, fy, wc_h / 2), "휨(풍하중)"))
    res.forces["f_long"] = f_long
    return res


def design(spec: BuildingSpec) -> DesignResult:
    if spec.structure_type == "portal_frame":
        return design_portal_frame(spec)
    return design_braced_frame(spec)
