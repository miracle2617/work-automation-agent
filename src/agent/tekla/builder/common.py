"""Connection builders shared by the frame builders.

All helpers create parts, bolt groups and welds directly in a :class:`SteelModel`.
Coordinates are global (mm); in-plane helpers use :class:`Plane2`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from agent.tekla.catalog import BOLTS, BoltSpec, Profile, plate_thickness
from agent.tekla.design import BasePlate, BraceEnd, ColumnSplice, EndPlate, ShearTab
from agent.tekla.geometry import (
    tidy_convex,
    Frame,
    Vec3,
    Z,
    clip_halfplane,
    convex_hull,
    rect,
    regular_polygon,
    round_up,
)
from agent.tekla.model import Part, SteelModel

# Tekla classes (colour groups)
CLS = {
    "column": "2",
    "girder": "3",
    "beam": "4",
    "purlin": "5",
    "girt": "5",
    "brace": "6",
    "strut": "6",
    "rod": "7",
    "plate": "8",
    "stiffener": "8",
    "anchor": "13",
    "rafter": "3",
    "wind_column": "2",
}

SETBACK = 10.0  # beam end gap to support face
BRACE_CLEAR = 25.0  # brace end clearance to column / beam faces
BRACE_GAP = 10.0  # gap between brace end and gusset edge


def snap(v: float, step: float = 1.0) -> float:
    return round(v / step) * step


def floor5(v: float) -> float:
    return math.floor(v / 5.0 + 1e-9) * 5.0


# ---------------------------------------------------------------- planes
@dataclass(frozen=True)
class Plane2:
    """A 2D drawing plane in 3D: P(a, b, w) = origin + u·a + v·b + n·w."""

    origin: Vec3
    u: Vec3
    v: Vec3

    @property
    def n(self) -> Vec3:
        return self.u.cross(self.v).unit()

    def p(self, a: float, b: float, w: float = 0.0) -> Vec3:
        return self.origin + self.u * a + self.v * b + self.n * w

    def d(self, a: float, b: float) -> Vec3:
        return (self.u * a + self.v * b).unit()

    def frame(self, w: float = 0.0) -> Frame:
        return Frame(self.p(0, 0, w), self.u, self.v, self.n)


def local_frame(origin: Vec3, ex: Vec3, ey: Vec3) -> Frame:
    ex = ex.unit()
    ey = (ey - ex * ey.dot(ex)).unit()
    return Frame(origin, ex, ey, ex.cross(ey).unit())


# ---------------------------------------------------------------- bolt layout helpers
def flange_gauges(b: float, tw: float, r: float, bolt: BoltSpec) -> list[float]:
    """Bolt lines across a flange of width b (symmetric about the web)."""
    e_min = max(1.25 * bolt.d, 26.0) + 2
    g_in = round_up(max(tw / 2 + r + bolt.across_flats / 2 + 8, tw / 2 + r + 3 + 1.25 * bolt.d + 1), 5)
    g_out = floor5(b / 2 - e_min)
    if b >= 250 and g_out - g_in >= 2.5 * bolt.d + 5:
        return [-g_out, -g_in, g_in, g_out]
    g = min(max(g_in, round_up((b / 2 + tw / 2 + r) / 2, 5)), g_out)
    return [-g, g]


def centered(n: int, pitch: float) -> list[float]:
    return [(k - (n - 1) / 2) * pitch for k in range(n)]


def row_offsets(rows: int, spacing: float) -> list[float]:
    return [0.0] if rows <= 1 else centered(rows, spacing)


def stiffener_poly(h: float, tf: float, tw: float, b: float, r: float, side: int, inset: float = 2.0) -> list[tuple[float, float]]:
    """Stiffener between the flanges of an H section (depth axis d, width axis w), corner-sniped."""
    a = h / 2 - tf
    s = min(r + 5, a / 3)
    w0, w1 = tw / 2, b / 2 - inset
    pts = [(-a, w0 + s), (-a + s, w0), (a - s, w0), (a, w0 + s), (a, w1), (-a, w1)]
    if side < 0:
        pts = [(d, -w) for d, w in reversed(pts)]
    return pts


# ---------------------------------------------------------------- columns
@dataclass
class ColumnInfo:
    part: Part
    profile: Profile
    center: Vec3  # x, y at z = 0
    D: Vec3  # depth direction (web plane)
    W: Vec3  # width direction
    z0: float
    z1: float
    stiffeners: list[tuple[float, float]] = field(default_factory=list)  # (z_bottom, z_top) occupied bands

    def point(self, d: float, w: float, z: float) -> Vec3:
        return Vec3(self.center.x, self.center.y, 0.0) + self.D * d + self.W * w + Z * z


def column_stiffeners(model: SteelModel, col: ColumnInfo, z: float, t: float, material: str, conn: str = "") -> list[Part]:
    """Pair of horizontal continuity stiffeners at elevation z (plate centre)."""
    for z0, z1 in col.stiffeners:
        if z0 - 1 <= z <= z1 + 1:
            return []
    if z + t / 2 > col.z1 - 1 or z - t / 2 < col.z0 + 1:
        return []  # the cap / base plate acts as the continuity plate
    p = col.profile
    parts = []
    frame = Frame(col.point(0, 0, z), col.D, col.W, col.D.cross(col.W).unit())
    for side in (1, -1):
        pl = model.plate("stiffener", "STIFFENER", frame, stiffener_poly(p.h, p.tf, p.tw, p.b, p.r, side), t, material,
                         CLS["stiffener"], "s", "S", connection=conn)
        model.weld(col.part, pl, max(6.0, math.ceil(0.7 * t)), 2 * (p.h - 2 * p.tf) + p.b / 2, shop=True, connection=conn)
        parts.append(pl)
    col.stiffeners.append((z - t / 2, z + t / 2))
    return parts


def base_plate(model: SteelModel, col: ColumnInfo, bp: BasePlate, material: str, fixed: bool) -> list[Part]:
    """Base plate (z = 0 … tp), anchor rods with nuts and plate washers, optional ribs."""
    conn = model.connection("base_plate", f"주각 BPL-{bp.thickness:g}x{bp.length:.0f}x{bp.width:.0f}, 앵커 {bp.anchors_per_side*2}-M{bp.anchor_d}",
                            [col.part], fixed=fixed).uid
    tp = bp.thickness
    frame = Frame(col.point(0, 0, tp / 2), col.D, col.W, col.D.cross(col.W).unit())
    plate = model.plate("base_plate", "BASE_PLATE", frame, rect(-bp.length / 2, bp.length / 2, -bp.width / 2, bp.width / 2), tp,
                        material, CLS["plate"], "bp", "BP", connection=conn)
    p = col.profile
    model.weld(col.part, plate, max(6.0, min(12.0, math.ceil(0.7 * p.tf))), 2 * (2 * p.b + p.h), shop=True, connection=conn)
    parts = [plate]
    d = bp.anchor_d
    e = bp.anchor_edge
    ds = [-(bp.length / 2 - e), bp.length / 2 - e]
    if bp.anchors_per_side <= 1:
        ws = [0.0]
    else:
        ws = [-(bp.width / 2 - e) + k * (bp.width - 2 * e) / (bp.anchors_per_side - 1) for k in range(bp.anchors_per_side)]
    from agent.tekla.catalog import round_bar

    rod = round_bar(d)
    washer_t = plate_thickness(max(9.0, d * 0.4))
    washer_a = round_up(max(3.0 * d, 70.0), 5)
    nut_h = 0.8 * d
    nut_r = 1.5 * d / 2 / math.cos(math.pi / 6)
    top = tp + washer_t + 2 * nut_h + 3 * 3.0
    for dd in ds:
        for ww in ws:
            base = col.point(dd, ww, 0.0)
            ar = model.member("anchor", "ANCHOR_ROD", rod, base + Z * (-bp.anchor_len), base + Z * top, col.D, "SS275",
                              CLS["anchor"], "ar", connection=conn)
            parts.append(ar)
            wf = Frame(base + Z * (tp + washer_t / 2), col.D, col.W, Z)
            washer = model.plate("washer", "PLATE_WASHER", wf, rect(-washer_a / 2, washer_a / 2, -washer_a / 2, washer_a / 2),
                                 washer_t, material, CLS["anchor"], "w", "AR", connection=conn)
            parts.append(washer)
            for k in range(2):
                nf = Frame(base + Z * (tp + washer_t + nut_h * (k + 0.5)), col.D, col.W, Z)
                nut = model.plate("nut", "NUT", nf, regular_polygon(nut_r, 6, math.pi / 6), nut_h, "SS400", CLS["anchor"], "n", "AR",
                                  connection=conn)
                parts.append(nut)
    # anchor holes (hole-only bolt groups through base plate and washers)
    washers = [q for q in parts if q.role == "washer"]
    model.bolt(col.point(0, 0, (tp + washer_t) / 2), col.D, Z, ds, ws, d, tp + washer_t, [plate, *washers], site=True, kind="anchor",
               connection=conn, tolerance=8.0 if d <= 24 else 10.0)
    if fixed:
        rib_t = plate_thickness(max(12.0, p.tw))
        rib_h = round_up(max(200.0, (bp.length - p.h) / 2 * 1.5), 10)
        proj = (bp.length - p.h) / 2 - 10
        rib_ws = [0.0] if bp.anchors_per_side == 2 else [-(bp.width / 2 - e) / 2, (bp.width / 2 - e) / 2]
        for side in (1, -1):
            for ww in rib_ws:
                origin = col.point(side * p.h / 2, ww, tp)
                rf = local_frame(origin, col.D * side, Z)
                poly = [(0, 0), (proj, 0), (proj, 30), (30, rib_h), (0, rib_h)]
                rib = model.plate("stiffener", "BASE_RIB", rf, poly, rib_t, material, CLS["stiffener"], "s", "S", connection=conn)
                model.weld(col.part, rib, 8, rib_h + proj, shop=True, connection=conn)
                model.weld(plate, rib, 8, proj, shop=True, connection=conn)
                parts.append(rib)
    return parts


def cap_plate(model: SteelModel, col: ColumnInfo, z_top: float, t: float, material: str) -> Part:
    p = col.profile
    frame = Frame(col.point(0, 0, z_top + t / 2), col.D, col.W, col.D.cross(col.W).unit())
    plate = model.plate("cap_plate", "CAP_PLATE", frame, rect(-p.h / 2, p.h / 2, -p.b / 2, p.b / 2), t, material, CLS["plate"], "cp", "CP")
    model.weld(col.part, plate, max(6.0, math.ceil(0.6 * p.tf)), 2 * (p.h + p.b), shop=True)
    return plate


def column_splice(model: SteelModel, lower: ColumnInfo, upper: ColumnInfo, z_s: float, sp: ColumnSplice, material: str) -> None:
    lo, up = lower.profile, upper.profile
    bolt = BOLTS[sp.bolt]
    same = lo.name == up.name
    conn = model.connection("column_splice", f"기둥 이음 {lo.name}/{up.name} M{sp.bolt} F10T", [lower.part, upper.part]).uid
    e, p = sp.edge, sp.pitch
    gap = 5.0
    b_pl = min(lo.b, up.b)
    gauges = flange_gauges(b_pl, max(lo.tw, up.tw), max(lo.r, up.r), bolt)
    rows = max(2, math.ceil(sp.flange_rows * 2 / len(gauges)))
    zs_lo = [-(gap + e + k * p) for k in range(rows)][::-1]
    zs_up = [gap + e + k * p for k in range(rows)]
    length = 2 * (gap + e * 2 + (rows - 1) * p)
    t_out = sp.outer_t if same else plate_thickness(sp.outer_t + sp.inner_t)
    filler = (lo.h - up.h) / 2 if (lo.h - up.h) / 2 >= 2.0 else 0.0
    for side in (1, -1):
        D = lower.D * side
        # outer plate
        f_out = local_frame(lower.point(side * (lo.h / 2 + t_out / 2), 0, z_s), lower.W, Z)
        outer = model.plate("splice_plate", "SPLICE_PLATE", f_out, rect(-b_pl / 2, b_pl / 2, -length / 2, length / 2), t_out,
                            material, CLS["plate"], "sp", "SP", connection=conn)
        inner_parts: list[Part] = []
        if same:
            w0 = lo.tw / 2 + lo.r + 3
            w1 = lo.b / 2
            for ws in (1, -1):
                f_in = local_frame(lower.point(side * (lo.h / 2 - lo.tf - sp.inner_t / 2), 0, z_s), lower.W, Z)
                poly = rect(w0, w1, -length / 2, length / 2) if ws > 0 else rect(-w1, -w0, -length / 2, length / 2)
                inner_parts.append(model.plate("splice_plate", "SPLICE_PLATE", f_in, poly, sp.inner_t, material, CLS["plate"], "sp",
                                               "SP", connection=conn))
        fill_parts: list[Part] = []
        if filler >= 1.5:
            f_f = local_frame(lower.point(side * (up.h / 2 + filler / 2), 0, z_s + gap + (length / 2 - gap) / 2), lower.W, Z)
            fill_parts.append(model.plate("filler", "FILLER", f_f, rect(-b_pl / 2, b_pl / 2, -(length / 2 - gap) / 2, (length / 2 - gap) / 2),
                                          filler, material, CLS["plate"], "f", "F", connection=conn))
        for col_info, prof, zs, extra in ((lower, lo, zs_lo, []), (upper, up, zs_up, fill_parts)):
            t_in = sp.inner_t if same else 0.0
            d_lo = prof.h / 2 - prof.tf - t_in
            d_hi = lo.h / 2 + t_out
            for k, ws in enumerate((1, -1)):  # one group per side of the web (each has its own inner plate)
                g_side = sorted(abs(g) for g in gauges if g * ws > 0)
                mid_w = ws * (g_side[0] + g_side[-1]) / 2
                ys = [g - (g_side[0] + g_side[-1]) / 2 for g in g_side]
                origin = lower.point(side * (d_lo + d_hi) / 2, mid_w, z_s)
                inner = [inner_parts[k]] if inner_parts else []
                xd = Z if side * ws > 0 else Z * -1.0
                xs = zs if xd.z > 0 else [-z for z in zs]
                model.bolt(origin, xd, D, xs, ys, sp.bolt, d_hi - d_lo, [col_info.part, outer, *inner, *extra], site=True,
                           connection=conn)
    # web plates
    hw = floor5(min(lo.h - 2 * lo.tf - 2 * lo.r, up.h - 2 * up.tf - 2 * up.r) - 10)
    n_c = max(1, int((hw - 2 * e) // p) + 1)
    web_cols = centered(n_c, min(p, (hw - 2 * e) / max(1, n_c - 1)) if n_c > 1 else p)
    zs_w_lo = [-(gap + e + k * p) for k in range(sp.web_rows)][::-1]
    zs_w_up = [gap + e + k * p for k in range(sp.web_rows)]
    lw = 2 * (gap + 2 * e + (sp.web_rows - 1) * p)
    wfill = (lo.tw - up.tw) / 2
    web_parts = []
    for ws in (1, -1):
        f_w = local_frame(lower.point(0, ws * (lo.tw / 2 + sp.web_t / 2), z_s), lower.D, Z)
        web_parts.append(model.plate("splice_plate", "SPLICE_PLATE", f_w, rect(-hw / 2, hw / 2, -lw / 2, lw / 2), sp.web_t, material,
                                     CLS["plate"], "sp", "SP", connection=conn))
    wf_parts = []
    if wfill >= 2.0:
        for ws in (1, -1):
            f_wf = local_frame(lower.point(0, ws * (up.tw / 2 + wfill / 2), z_s + gap + (lw / 2 - gap) / 2), lower.D, Z)
            wf_parts.append(model.plate("filler", "FILLER", f_wf, rect(-hw / 2, hw / 2, -(lw / 2 - gap) / 2, (lw / 2 - gap) / 2),
                                        max(wfill, 1.0), material, CLS["plate"], "f", "F", connection=conn))
    for col_info, zs, extra in ((lower, zs_w_lo, []), (upper, zs_w_up, wf_parts)):
        model.bolt(lower.point(0, 0, z_s), Z, lower.W, zs, web_cols, sp.bolt, lo.tw + 2 * sp.web_t,
                   [col_info.part, *web_parts, *extra], site=True, connection=conn)
    # erection: shop-weld the splice plates to the lower column? (no: field bolted both sides)


# ---------------------------------------------------------------- beam end connections
@dataclass
class BeamEnd:
    """Describes one end of a horizontal beam for connection builders."""

    beam: Part
    profile: Profile
    at_start: bool

    @property
    def frame(self) -> Frame:
        return self.beam.mframe

    @property
    def point(self) -> Vec3:  # end point on the axis
        assert self.beam.start is not None and self.beam.end is not None
        return self.beam.start if self.at_start else self.beam.end

    @property
    def out(self) -> Vec3:
        """Unit vector from the support face into the beam."""
        f = self.frame
        return f.ex if self.at_start else f.ex * -1.0


def fit_tab(tab: ShearTab, clear: float) -> ShearTab:
    """Reduce rows (adding a bolt column) until the tab fits in the clear web height."""
    rows, cols = tab.rows, tab.cols
    while rows > 1 and (rows - 1) * tab.pitch + 2 * tab.edge > clear:
        total = rows * cols
        rows -= 1
        cols = max(cols, math.ceil(total / rows))
    edge = tab.edge
    if (rows - 1) * tab.pitch + 2 * edge > clear:
        edge = max(25.0, (clear - (rows - 1) * tab.pitch) / 2)
    return ShearTab(tab.bolt, rows, cols, tab.pitch, edge, tab.thickness, tab.weld, tab.vu, tab.ratio)


def shear_tab_connection(
    model: SteelModel,
    support: Part,
    end: BeamEnd,
    face_dist: float,
    tab: ShearTab,
    zone: tuple[float, float],
    material: str,
    kind: str,
    description: str,
    support_tw: float = 0.0,
) -> Part:
    """Single plate welded to the support face, bolted to the beam web.

    face_dist: distance from the beam end back to the support face (setback).
    zone: usable (y0, y1) range on the beam web in member-local depth coordinates.
    """
    f = end.frame
    p = end.profile
    out = end.out
    tab = fit_tab(tab, zone[1] - zone[0])
    conn = model.connection(kind, description, [support, end.beam], bolts=f"M{tab.bolt}", rows=tab.rows, cols=tab.cols).uid
    face = end.point - out * face_dist
    e_beam = max(tab.edge, 35.0)
    a0 = face_dist + e_beam
    length = a0 + (tab.cols - 1) * tab.pitch + tab.edge
    height = (tab.rows - 1) * tab.pitch + 2 * tab.edge
    y_mid = (zone[0] + zone[1]) / 2
    side = f.ez
    t = tab.thickness if face_dist < 30 else plate_thickness(max(tab.thickness, 12.0))
    origin = face + side * (p.tw / 2 + t / 2) + f.ey * y_mid
    pf = local_frame(origin, out, f.ey)
    plate = model.plate("shear_tab", "SHEAR_TAB", pf, rect(0, length, -height / 2, height / 2), t, material, CLS["plate"], "pl", "PL",
                        connection=conn)
    model.weld(support, plate, tab.weld, height, shop=True, connection=conn)
    bolt_center = face + out * (a0 + (tab.cols - 1) * tab.pitch / 2) + f.ey * y_mid + side * (t / 2)
    model.bolt(bolt_center, out, side, centered(tab.cols, tab.pitch), row_offsets(tab.rows, tab.pitch), tab.bolt, p.tw + t,
               [end.beam, plate], site=True, connection=conn)
    return plate


def end_plate_connection(
    model: SteelModel,
    col: ColumnInfo,
    end: BeamEnd,
    ep: EndPlate,
    material: str,
) -> Part:
    """Extended end plate (both flanges) welded to the beam end and bolted to the column flange.

    The beam end point must already sit on the end-plate's beam-side face.
    """
    f = end.frame
    p = end.profile
    out = end.out
    conn = model.connection("end_plate", f"엔드플레이트 모멘트접합 PL-{ep.thickness:g}, {4 + 4*ep.inner_rows}x2-M{ep.bolt}",
                            [col.part, end.beam], mu=ep.mu).uid
    face = end.point - out * ep.thickness
    height = p.h + 2 * ep.extension
    pf = local_frame(face + out * (ep.thickness / 2), f.ez, f.ey)
    plate = model.plate("end_plate", "END_PLATE", pf, rect(-ep.width / 2, ep.width / 2, -height / 2, height / 2), ep.thickness,
                        material, CLS["plate"], "ep", "EP", connection=conn)
    model.weld(end.beam, plate, p.tf, 2 * p.b, shop=True, kind="cjp", connection=conn)
    model.weld(end.beam, plate, max(6.0, math.ceil(0.7 * p.tw)), 2 * (p.h - 2 * p.tf), shop=True, connection=conn)
    bolt = BOLTS[ep.bolt]
    rows = [p.h / 2 + ep.pf, p.h / 2 - p.tf - ep.pf]
    if ep.inner_rows >= 2:
        rows.append(p.h / 2 - p.tf - ep.pf - bolt.pitch)
    rows = rows + [-r for r in rows]
    rows.sort()
    tfc = col.profile.tf
    center = face + out * ((ep.thickness - tfc) / 2)
    model.bolt(center, f.ey, out, rows, [-ep.gauge / 2, ep.gauge / 2], ep.bolt, ep.thickness + tfc, [plate, col.part], site=True,
               connection=conn)
    # column continuity stiffeners flush with the beam flanges
    top = end.point.z + p.h / 2
    st = ep.stiffener_t
    column_stiffeners(model, col, top - st / 2, st, material, conn)
    column_stiffeners(model, col, top - p.h + st / 2, st, material, conn)
    return plate


def beam_web_stiffeners(model: SteelModel, beam: Part, x_local: float, t: float, material: str, conn: str = "") -> list[Part]:
    p = beam.profile
    assert p is not None
    f = beam.mframe
    parts = []
    origin = f.to_global(x_local, 0, 0)
    fr = Frame(origin, f.ey, f.ez, f.ey.cross(f.ez).unit())
    for side in (1, -1):
        pl = model.plate("stiffener", "STIFFENER", fr, stiffener_poly(p.h, p.tf, p.tw, p.b, p.r, side, inset=5), t, material,
                         CLS["stiffener"], "s", "S", connection=conn)
        model.weld(beam, pl, max(6.0, math.ceil(0.7 * t)), 2 * (p.h - 2 * p.tf), shop=True, connection=conn)
        parts.append(pl)
    return parts


# ---------------------------------------------------------------- gussets
@dataclass
class BraceEndGeom:
    key: tuple
    d: tuple[float, float]  # unit direction from the work point into the brace
    hb: float
    design: BraceEnd
    tw: float
    s_end: float = 0.0
    s_gusset: float = 0.0


@dataclass
class JointGeom:
    plane: Plane2
    wp: tuple[float, float]
    ends: list[BraceEndGeom]
    clear_faces: list[tuple[tuple[float, float], float]]  # n·p >= c (obstacles), clearance applied on top
    weld_faces: list[tuple[tuple[float, float], float, Part, bool]]  # n·p >= c ; gusset welded along n·p = c
    poly: list[tuple[float, float]] = field(default_factory=list)
    thickness: float = 0.0


def _dot(a: tuple[float, float], b: tuple[float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1]


def solve_joint(j: JointGeom) -> None:
    W = j.wp
    for e in j.ends:
        nrm = (-e.d[1], e.d[0])
        cons: list[tuple[tuple[float, float], float, float]] = [(n, c, BRACE_CLEAR) for n, c in j.clear_faces]
        for other in j.ends:
            if other is e:
                continue
            diff = (e.d[0] - other.d[0], e.d[1] - other.d[1])
            ln = math.hypot(*diff)
            if ln < 1e-6:
                continue
            n = (diff[0] / ln, diff[1] / ln)
            cons.append((n, _dot(n, W), 15.0))
        s = 60.0
        back = BRACE_GAP + e.design.splice_len_one_side  # splice plates reach this far past the brace end
        for n, c, clr in cons:
            nd = _dot(n, e.d)
            if nd <= 1e-6:
                continue
            req = (c + clr - _dot(n, W) + e.hb / 2 * abs(_dot(n, nrm))) / nd
            req_sp = (c + 15.0 - _dot(n, W) + e.design.splice_h / 2 * abs(_dot(n, nrm))) / nd + back
            s = max(s, req, req_sp)
        e.s_end = math.ceil(s / 5) * 5
        e.s_gusset = e.s_end - BRACE_GAP
    pts: list[tuple[float, float]] = []
    for e in j.ends:
        nrm = (-e.d[1], e.d[0])
        lg = e.design.splice_len_one_side
        half = max(e.hb / 2, e.design.splice_h / 2 + 15)
        for s in (e.s_gusset, e.s_gusset - lg - 15):
            for t in (-half, half):
                pts.append((W[0] + e.d[0] * s + nrm[0] * t, W[1] + e.d[1] * s + nrm[1] * t))
    base = list(pts)
    for n, c, _part, _shop in j.weld_faces:
        for q in base:
            k = _dot(n, q) - c
            pts.append((q[0] - n[0] * k, q[1] - n[1] * k))
    if len(j.weld_faces) == 2:
        (n1, c1, *_), (n2, c2, *_) = j.weld_faces
        det = n1[0] * n2[1] - n1[1] * n2[0]
        if abs(det) > 1e-9:
            pts.append(((c1 * n2[1] - c2 * n1[1]) / det, (n1[0] * c2 - n2[0] * c1) / det))
    poly = convex_hull(pts)
    for n, c, _part, _shop in j.weld_faces:
        poly = clip_halfplane(poly, (-n[0], -n[1]), -c)
    for e in j.ends:
        poly = clip_halfplane(poly, e.d, e.s_gusset + _dot(e.d, W))
    j.poly = tidy_convex([(snap(a), snap(b)) for a, b in poly])
    j.thickness = max(e.design.gusset_t for e in j.ends)


def build_gusset(model: SteelModel, j: JointGeom, braces: dict[tuple, Part], material: str, description: str) -> Part:
    """Create gusset, splice plates, fillers, bolts and welds for a solved joint."""
    pl = j.plane
    involved = [braces[e.key] for e in j.ends] + [wf[2] for wf in j.weld_faces]
    conn = model.connection("brace_gusset", description, involved).uid
    tg = j.thickness
    gusset = model.plate("gusset", "GUSSET", pl.frame(), j.poly, tg, material, CLS["plate"], "gp", "GP", connection=conn)
    for n, c, part, shop in j.weld_faces:
        length = 0.0
        for i in range(len(j.poly)):
            a, b = j.poly[i], j.poly[(i + 1) % len(j.poly)]
            if abs(_dot(n, a) - c) < 1.0 and abs(_dot(n, b) - c) < 1.0:
                length += math.dist(a, b)
        if length > 0:
            model.weld(part, gusset, max(6.0, math.ceil(0.7 * tg)), length, shop=shop, connection=conn)
    W = j.wp
    for e in j.ends:
        brace = braces[e.key]
        de = e.design
        bolt = BOLTS[de.bolt]
        lg = de.splice_len_one_side
        d3 = pl.d(*e.d)
        n3 = pl.d(-e.d[1], e.d[0])
        s0 = e.s_gusset - lg
        s1 = e.s_end + lg
        origin = pl.p(W[0], W[1])
        for side in (1, -1):
            sf = Frame(origin + pl.n * (side * (tg / 2 + de.splice_t / 2)), d3, n3, d3.cross(n3).unit())
            sp = model.plate("splice_plate", "SPLICE_PLATE", sf, rect(s0, s1, -de.splice_h / 2, de.splice_h / 2), de.splice_t, material,
                             CLS["plate"], "sp", "SP", connection=conn)
            if side == 1:
                sp_a = sp
            else:
                sp_b = sp
        fillers = []
        filler = (tg - e.tw) / 2
        if filler >= 2.0:
            for side in (1, -1):
                ff = Frame(origin + pl.n * (side * (e.tw / 2 + filler / 2)), d3, n3, d3.cross(n3).unit())
                fillers.append(model.plate("filler", "FILLER", ff, rect(e.s_end, s1, -de.splice_h / 2, de.splice_h / 2), filler, material,
                                           CLS["plate"], "f", "F", connection=conn))
        row_sp = max(2.5 * de.bolt, min(de.splice_h - 2 * max(1.5 * de.bolt, 30.0), bolt.gauge))
        ys = row_offsets(de.rows, row_sp)
        xs = centered(de.cols, de.pitch)
        grip = tg + 2 * de.splice_t
        model.bolt(origin + d3 * (e.s_gusset - lg / 2), d3, pl.n, xs, ys, de.bolt, grip, [gusset, sp_a, sp_b], site=True, connection=conn)
        model.bolt(origin + d3 * (e.s_end + lg / 2), d3, pl.n, xs, ys, de.bolt, grip, [brace, sp_a, sp_b, *fillers], site=True,
                   connection=conn)
    return gusset
