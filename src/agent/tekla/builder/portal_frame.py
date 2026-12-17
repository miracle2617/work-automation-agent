"""Single-storey portal frame (warehouse / factory) builder.

Layout
- Frames lie in YZ planes at the X grid lines (frame spacing = spans_x); span along Y.
- Columns: depth along Y. Rafters meet the inner column flange with haunched, extended end plates.
- Apex: bolted end plates. Long rafters get bolted end-plate splices.
- Roof: H purlins bolted through flanges; side walls: H girts on the outer column flanges.
- Eave struts between frames, rod X-bracing (walls and roof) with fin plates, tabs and turnbuckles.
- Gables: wind columns (depth along X) with slotted fin plates under the rafter, gable girts.
"""

from __future__ import annotations

import math

from agent.tekla.builder.common import (
    CLS,
    SETBACK,
    BeamEnd,
    ColumnInfo,
    base_plate,
    cap_plate,
    column_stiffeners,
    floor5,
    local_frame,
    shear_tab_connection,
)
from agent.tekla.builder.braced_frame import grid_letter
from agent.tekla.catalog import BOLTS, Profile, plate_thickness, round_bar, steel
from agent.tekla.design import (
    DesignResult,
    braced_bay_indices,
    design_base_plate,
    design_end_plate,
    design_shear_tab,
    portal_geometry,
    tension_capacity,
)
from agent.tekla.geometry import X, Y, Z, Frame, Vec3, clip_halfplane, convex_hull, rect, tidy_convex
from agent.tekla.model import Part, SteelModel

PURLIN_BOLT = 16
GIRT_BOLT = 16


class PortalBuilder:
    def __init__(self, res: DesignResult) -> None:
        self.res = res
        self.spec = spec = res.spec
        grade = steel(spec.steel_grade)
        self.mat, self.fy, self.fu = grade.name, grade.fy, grade.fu
        self.bolt_d = spec.bolt_diameter
        self.m = SteelModel(spec.name)
        self.xs = [0.0]
        for s in spec.spans_x:
            self.xs.append(self.xs[-1] + s)
        self.y_cols = [0.0]
        for s in spec.spans_y:
            self.y_cols.append(self.y_cols[-1] + s)
        self.span = self.y_cols[-1]
        self.rafter: Profile = res.profiles["rafter"]
        self.column: Profile = res.profiles["column"]
        self.g = portal_geometry(spec, self.rafter)
        self.theta = self.g["theta"]
        self.tan, self.cos, self.sin = math.tan(self.theta), math.cos(self.theta), math.sin(self.theta)
        self.eave = spec.eave_height
        m = self.m
        m.grid_x = [(str(i + 1), x) for i, x in enumerate(self.xs)]
        m.grid_y = [(grid_letter(j), y) for j, y in enumerate(self.y_cols)]
        m.levels = [("GL", 0.0), ("EAVE", self.eave), ("RIDGE", self.eave + self.g["rise"])]
        # knee / haunch geometry (local coordinate yl measured from the column centre into the span)
        self.ep = design_end_plate(res.forces.get("mu_knee", 300.0), res.forces.get("vu_knee", 150.0), self.rafter, self.fy, self.bolt_d,
                                   depth=2 * self.rafter.h)
        self.ep_apex = design_end_plate(res.forces.get("mu_apex", 150.0), res.forces.get("vu_knee", 150.0) * 0.5, self.rafter, self.fy,
                                        self.bolt_d)
        self.y_face = self.column.h / 2
        self.y_r0 = self.y_face + self.ep.thickness
        self.haunch_len = round(self.span / 10 / 50) * 50
        self.haunch_depth = self.rafter.h / self.cos  # vertical, added below the rafter at the face
        self.t_hf = plate_thickness(max(self.rafter.tf, 9.0))
        self.y_apex_face = self.span / 2 - self.ep_apex.thickness  # left rafter end (local)
        self.cols: dict[tuple[int, int], ColumnInfo] = {}
        self.rafters: dict[tuple[int, int], list[Part]] = {}  # (frame, side) -> pieces (from knee to apex)
        self.strut_z: tuple[float, float] = (0.0, 0.0)
        self.fins: dict[tuple, list] = {}

    # ------------------------------------------------------------ coordinates
    def Y(self, side: int, yl: float) -> float:
        return yl if side == 0 else self.span - yl

    def sgn(self, side: int) -> float:
        return 1.0 if side == 0 else -1.0

    def z_top(self, yl: float) -> float:
        """Rafter top surface elevation at local horizontal coordinate yl (from the eave column centre)."""
        return self.eave + yl * self.tan

    def z_bot(self, yl: float) -> float:
        return self.z_top(yl) - self.rafter.h / self.cos

    def z_axis(self, yl: float) -> float:
        return self.z_top(yl) - self.rafter.h / 2 / self.cos

    def P(self, x: float, side: int, yl: float, z: float) -> Vec3:
        return Vec3(x, self.Y(side, yl), z)

    def slope_dir(self, side: int) -> Vec3:
        return Vec3(0, self.sgn(side) * self.cos, self.sin)

    def roof_normal(self, side: int) -> Vec3:
        return Vec3(0, -self.sgn(side) * self.sin, self.cos)

    def z_bot_global(self, y: float) -> float:
        yl = min(y, self.span - y)
        return self.z_bot(yl)

    # ------------------------------------------------------------ build
    def build(self) -> SteelModel:
        for i in range(len(self.xs)):
            self.frame(i)
        self.purlins()
        self.side_walls()
        self.eave_struts()
        self.rod_bracing()
        if self.spec.wind_columns:
            for gi in (0, len(self.xs) - 1):
                self.gable(gi)
        return self.m

    # ------------------------------------------------------------ main frame
    def frame(self, i: int) -> None:
        m, spec, res = self.m, self.spec, self.res
        x = self.xs[i]
        bay = max(spec.spans_x) / 1000
        half = self.span / 2000
        pu = (1.2 * (spec.roof_dl + 0.3) + 1.6 * max(spec.roof_live_load, spec.snow_load)) * bay * half
        tu = max(0.0, 1.3 * 0.8 * spec.wind_pressure - 0.9 * spec.roof_dl) * bay * half
        fixed = spec.base == "fixed"
        bp = design_base_plate(pu, tu, res.forces.get("mu_knee", 0.0) * 0.5 if fixed else 0.0, self.column, self.fy, spec.concrete_fc, fixed)
        ep = self.ep
        p = self.column
        # end plate vertical extent at the knee (local z)
        z_top_face = self.z_top(self.y_r0)
        z_hb = self.z_bot(self.y_r0) - self.haunch_depth  # haunch flange top line at the face
        z_ep_top = z_top_face + ep.extension
        z_ep_bot = z_hb - self.t_hf / self.cos - 25
        for side in (0, 1):
            y_c = self.Y(side, 0.0)
            col_top = z_ep_top
            col = m.member("column", "COLUMN", p, Vec3(x, y_c, bp.thickness), Vec3(x, y_c, col_top), Y, self.mat, CLS["column"], "C",
                           grid=f"{m.grid_x[i][0]}-{m.grid_y[0 if side == 0 else -1][0]}")
            info = ColumnInfo(col, p, Vec3(x, y_c, 0), Y, Z.cross(Y), bp.thickness, col_top)
            self.cols[(i, 0 if side == 0 else len(self.y_cols) - 1)] = info
            base_plate(m, info, bp, self.mat, fixed)
            cap_plate(m, info, col_top, plate_thickness(max(16.0, 0.6 * p.tf)), self.mat)
            self.knee(i, side, info, z_top_face, z_hb, z_ep_top, z_ep_bot)
        for j in range(1, len(self.y_cols) - 1):
            self.prop(i, j, bp)
        self.apex(i)

    def knee(self, i: int, side: int, col: ColumnInfo, z_top_face: float, z_hb: float, z_ep_top: float, z_ep_bot: float) -> None:
        m, r, ep = self.m, self.rafter, self.ep
        x = self.xs[i]
        s = self.sgn(side)
        conn = m.connection("knee", f"헌치 단부 엔드플레이트 모멘트접합 PL-{ep.thickness:g}, M{ep.bolt} F10T, 헌치길이 {self.haunch_len:.0f}",
                            [col.part], mu=ep.mu).uid
        # rafter pieces from knee to apex (splices if needed)
        y0, y1 = self.y_r0, self.y_apex_face
        length = (y1 - y0) / self.cos
        n_pieces = max(1, math.ceil(length / self.spec.max_piece_length))
        cuts = [y0 + (y1 - y0) * k / n_pieces for k in range(1, n_pieces)]
        cuts = [self._splice_position(yc) for yc in cuts]
        ys = [y0] + cuts + [y1]
        pieces: list[Part] = []
        up = self.roof_normal(side)
        tp_s = 0.0
        sp_ep = None
        if cuts:
            sp_ep = design_end_plate(self.res.forces.get("mu_apex", 150.0) * 1.3, self.res.forces.get("vu_knee", 150.0) * 0.7, r, self.fy,
                                     self.bolt_d)
            tp_s = sp_ep.thickness
        for k in range(len(ys) - 1):
            ya, yb = ys[k], ys[k + 1]
            a = self.P(x, side, ya, self.z_axis(ya))
            b = self.P(x, side, yb, self.z_axis(yb))
            d = (b - a).unit()
            if k > 0:
                a = a + d * tp_s
            if k < len(ys) - 2:
                b = b - d * tp_s
            part = m.member("rafter", "RAFTER", r, a, b, up, self.mat, CLS["rafter"], "R",
                            grid=f"{m.grid_x[i][0]}/{'L' if side == 0 else 'R'}{k + 1}")
            pieces.append(part)
        # fittings: vertical planes at the knee end plate and the apex plate
        pieces[0].fittings.append((self.P(x, side, y0, 0.0), Vec3(0, -s, 0)))
        pieces[-1].fittings.append((self.P(x, side, y1, 0.0), Vec3(0, s, 0)))
        self.rafters[(i, side)] = pieces
        raf = pieces[0]
        # knee end plate (vertical, in plane y = face … face + tp)
        y_mid = self.Y(side, self.y_face + ep.thickness / 2)
        ef = local_frame(Vec3(x, y_mid, 0.0), X, Z)
        plate = m.plate("end_plate", "END_PLATE", ef, rect(-ep.width / 2, ep.width / 2, z_ep_bot, z_ep_top), ep.thickness, self.mat,
                        CLS["plate"], "ep", "EP", connection=conn)
        m.weld(raf, plate, r.tf, 2 * r.b, shop=True, kind="cjp", connection=conn)
        m.weld(raf, plate, max(6.0, math.ceil(0.7 * r.tw)), 2 * r.h, shop=True, connection=conn)
        # haunch web (triangle under the rafter bottom flange) and haunch flange plate
        tip = self.y_r0 + self.haunch_len
        A = (self.y_r0, self.z_bot(self.y_r0))
        T = (tip, self.z_bot(tip))
        Pf = (self.y_r0, z_hb)
        hw_t = plate_thickness(max(r.tw, 9.0))
        wf = local_frame(Vec3(x, 0, 0), Y, Z)
        web_poly = [(self.Y(side, A[0]), A[1]), (self.Y(side, T[0]), T[1]), (self.Y(side, Pf[0]), Pf[1])]
        hweb = m.plate("haunch_web", "HAUNCH_WEB", wf, web_poly, hw_t, self.mat, CLS["plate"], "hw", "HW", connection=conn)
        m.weld(raf, hweb, max(6.0, math.ceil(0.7 * hw_t)), math.dist(A, T), shop=True, connection=conn)
        m.weld(plate, hweb, max(6.0, math.ceil(0.7 * hw_t)), A[1] - Pf[1], shop=True, connection=conn)
        # flange plate below the line Pf → T
        dy, dz = T[0] - Pf[0], T[1] - Pf[1]
        ln = math.hypot(dy, dz)
        dir_l = Vec3(0, s * dy / ln, dz / ln)
        n_down = Vec3(0, s * dz / ln, -dy / ln)  # perpendicular, pointing below the line
        t = self.t_hf
        start = Vec3(x, self.Y(side, Pf[0]), Pf[1])
        trim = 0.0  # the plate end is square to the line: its lower corner already stands off the end plate
        ff = Frame(start + n_down * (t / 2), dir_l, X, dir_l.cross(X).unit())
        hfl = m.plate("haunch_flange", "HAUNCH_FLANGE", ff, rect(trim, ln, -r.b / 2, r.b / 2), t, self.mat, CLS["plate"], "hf", "HF",
                      connection=conn)
        m.weld(hweb, hfl, max(6.0, math.ceil(0.7 * hw_t)), ln, shop=True, connection=conn)
        m.weld(plate, hfl, t, r.b, shop=True, kind="cjp", connection=conn)
        # bolts: extension row, rows under the top flange, web rows, row above the haunch flange
        bolt = BOLTS[ep.bolt]
        rows = [z_top_face + ep.pf, z_top_face - r.tf / self.cos - ep.pf]
        if ep.inner_rows >= 2:
            rows.append(rows[-1] - bolt.pitch)
        z_low = z_hb + ep.pf
        top_inner = rows[-1]
        n_mid = max(0, math.ceil((top_inner - z_low) / (2.5 * bolt.pitch)) - 1)
        for k in range(1, n_mid + 1):
            rows.append(top_inner - (top_inner - z_low) * k / (n_mid + 1))
        rows.append(z_low)
        rows = sorted(rows)
        z_mid = (rows[0] + rows[-1]) / 2
        origin = Vec3(x, self.Y(side, self.y_face + (ep.thickness - col.profile.tf) / 2), z_mid)
        m.bolt(origin, Z, Vec3(0, s, 0), [z - z_mid for z in rows], [-ep.gauge / 2, ep.gauge / 2], ep.bolt,
               ep.thickness + col.profile.tf, [plate, col.part], site=True, connection=conn)
        # column stiffeners at the rafter top flange and at the haunch flange
        st = plate_thickness(max(r.tf, 9.0))
        z_s1 = self.z_top(self.y_face) - r.tf / 2 / self.cos
        z_s2 = z_hb - t / 2
        column_stiffeners(m, col, z_s1, st, self.mat, conn)
        column_stiffeners(m, col, z_s2, st, self.mat, conn)
        if side == 0:
            self.strut_z = (z_s2 + st / 2, z_s1 - st / 2)
        # rafter splices
        for k, yc in enumerate(cuts):
            assert sp_ep is not None
            self._rafter_splice(i, side, pieces[k], pieces[k + 1], yc, sp_ep)

    def _splice_position(self, y_ideal: float) -> float:
        """Splice between two purlins, outside the haunch."""
        ys = self._purlin_positions()
        best = y_ideal
        cands = [(a + b) / 2 for a, b in zip(ys, ys[1:])]
        cands = [c for c in cands if c > self.y_r0 + self.haunch_len + 500]
        # keep the splice end plates clear of interior column heads (cap plates, rafter bolts)
        props = [min(y, self.span - y) for y in self.y_cols[1:-1]]
        clear = self.column.h / 2 + 250
        free = [c for c in cands if all(abs(c - yp) > clear for yp in props)]
        cands = free or cands
        if cands:
            best = min(cands, key=lambda c: abs(c - y_ideal))
        return best

    def _rafter_splice(self, i: int, side: int, a: Part, b: Part, yc: float, ep) -> None:
        m, r = self.m, self.rafter
        x = self.xs[i]
        d = self.slope_dir(side)
        up = self.roof_normal(side)
        center = self.P(x, side, yc, self.z_axis(yc))
        conn = m.connection("rafter_splice", f"라프터 이음 엔드플레이트 PL-{ep.thickness:g}x2, M{ep.bolt}", [a, b]).uid
        height = r.h + 2 * ep.extension
        plates = []
        for sgn_p, part in ((-1, a), (1, b)):
            pf = Frame(center + d * (sgn_p * ep.thickness / 2), X, up, X.cross(up).unit())
            pl = m.plate("end_plate", "END_PLATE", pf, rect(-ep.width / 2, ep.width / 2, -height / 2, height / 2), ep.thickness, self.mat,
                         CLS["plate"], "ep", "EP", connection=conn)
            m.weld(part, pl, r.tf, 2 * r.b, shop=True, kind="cjp", connection=conn)
            m.weld(part, pl, max(6.0, math.ceil(0.7 * r.tw)), 2 * (r.h - 2 * r.tf), shop=True, connection=conn)
            plates.append(pl)
        bolt = BOLTS[ep.bolt]
        rows = [r.h / 2 + ep.pf, r.h / 2 - r.tf - ep.pf]
        if ep.inner_rows >= 2:
            rows.append(r.h / 2 - r.tf - ep.pf - bolt.pitch)
        rows = sorted(rows + [-v for v in rows])
        m.bolt(center, up, d, rows, [-ep.gauge / 2, ep.gauge / 2], ep.bolt, 2 * ep.thickness, plates, site=True, connection=conn)

    def apex(self, i: int) -> None:
        m, r, ep = self.m, self.rafter, self.ep_apex
        x = self.xs[i]
        left, right = self.rafters[(i, 0)][-1], self.rafters[(i, 1)][-1]
        conn = m.connection("apex", f"용마루 엔드플레이트 접합 PL-{ep.thickness:g}x2, M{ep.bolt}", [left, right]).uid
        z_t = self.z_top(self.y_apex_face)
        apex_prop = any(abs(yc - self.span / 2) < self.column.h / 2 + 50 for yc in self.y_cols[1:-1])
        z_b = self.z_bot(self.y_apex_face) if apex_prop else self.z_bot(self.span / 2) - ep.extension
        plates = []
        for side, part in ((0, left), (1, right)):
            yc = self.Y(side, self.span / 2 - ep.thickness / 2)
            pf = local_frame(Vec3(x, yc, 0.0), X, Z)
            pl = m.plate("end_plate", "END_PLATE", pf, rect(-ep.width / 2, ep.width / 2, z_b, z_t), ep.thickness, self.mat, CLS["plate"],
                         "ep", "EP", connection=conn)
            m.weld(part, pl, r.tf, 2 * r.b, shop=True, kind="cjp", connection=conn)
            m.weld(part, pl, max(6.0, math.ceil(0.7 * r.tw)), 2 * r.h, shop=True, connection=conn)
            plates.append(pl)
        bolt = BOLTS[ep.bolt]
        top_row = z_t - r.tf / self.cos - ep.pf
        bot_in = self.z_bot(self.span / 2) + r.tf / self.cos + ep.pf
        rows = [top_row, bot_in] + ([] if apex_prop else [self.z_bot(self.span / 2) - ep.pf])
        n_mid = max(0, math.ceil((top_row - bot_in) / (2.5 * bolt.pitch)) - 1)
        rows += [top_row - (top_row - bot_in) * k / (n_mid + 1) for k in range(1, n_mid + 1)]
        rows.sort()
        z_mid = (rows[0] + rows[-1]) / 2
        m.bolt(Vec3(x, self.span / 2, z_mid), Z, Y, [z - z_mid for z in rows], [-ep.gauge / 2, ep.gauge / 2], ep.bolt,
               2 * ep.thickness, plates, site=True, connection=conn)

    def prop(self, i: int, j: int, bp) -> None:
        """Interior column (pinned at the rafter) with cap plate(s) parallel to the rafter bottom."""
        m, p, r = self.m, self.column, self.rafter
        x, y = self.xs[i], self.y_cols[j]
        tcap = plate_thickness(max(16.0, 0.6 * p.tf))
        apex_prop = abs(y - self.span / 2) < p.h / 2 + 50
        col = m.member("column", "COLUMN", p, Vec3(x, y, bp.thickness), Vec3(x, y, self.z_bot_global(y)), Y, self.mat, CLS["column"],
                       "C", grid=f"{m.grid_x[i][0]}-{m.grid_y[j][0]}")
        info = ColumnInfo(col, p, Vec3(x, y, 0), Y, Z.cross(Y), bp.thickness, self.z_bot_global(y))
        self.cols[(i, j)] = info
        base_plate(m, info, bp, self.mat, False)
        conn = m.connection("prop_head", f"중간기둥 두부 핀접합 PL-{tcap:g}", [col]).uid
        tp_a = self.ep_apex.thickness
        sides = [0, 1] if apex_prop else [0 if y < self.span / 2 else 1]
        for side in sides:
            n = self.roof_normal(side)
            d = self.slope_dir(side)
            s = self.sgn(side)
            if apex_prop:
                ref = Vec3(x, self.span / 2, self.z_bot(self.span / 2))
                y_lo, y_hi = (y - p.h / 2, self.span / 2 - tp_a - 3) if side == 0 else (self.span / 2 + tp_a + 3, y + p.h / 2)
            else:
                ref = Vec3(x, y, self.z_bot_global(y))
                y_lo, y_hi = y - p.h / 2, y + p.h / 2
            col.fittings.append((ref - Z * (tcap / self.cos), n))
            centre_y = (y_lo + y_hi) / 2
            c = Vec3(x, centre_y, self.z_bot_global(centre_y)) - n * (tcap / 2)
            half_s = (y_hi - y_lo) / 2 / self.cos
            pf = Frame(c, d, X, d.cross(X).unit())
            cap = m.plate("cap_plate", "CAP_PLATE", pf, rect(-half_s, half_s, -p.b / 2, p.b / 2), tcap, self.mat, CLS["plate"], "cp", "CP",
                          connection=conn)
            m.weld(col, cap, max(6.0, math.ceil(0.6 * p.tf)), 2 * (p.h + p.b) / len(sides), shop=True, connection=conn)
            raf = self._rafter_at(i, side, centre_y)
            g = min(p.b, r.b) - 2 * 45
            lo, hi = y_lo + 45, y_hi - 45
            if apex_prop:
                if side == 0:
                    hi = min(hi, self.span / 2 - tp_a - 50)
                else:
                    lo = max(lo, self.span / 2 + tp_a + 50)
            ys_b = [lo, hi] if hi - lo > 80 else [(lo + hi) / 2]
            xs = [s * (yb - centre_y) / self.cos for yb in ys_b]
            if xs[0] > xs[-1]:
                xs = xs[::-1]
            m.bolt(c + n * (r.tf / 2), d, n, xs, [-g / 2, g / 2], self.bolt_d or 20, tcap + r.tf, [cap, raf], site=True, connection=conn)

    def _rafter_at(self, i: int, side: int, y: float) -> Part:
        best = None
        for part in self.rafters[(i, side)]:
            assert part.start is not None and part.end is not None
            lo, hi = sorted((part.start.y, part.end.y))
            if lo - 300 <= y <= hi + 300:
                best = part
        return best or self.rafters[(i, side)][0]

    # ------------------------------------------------------------ purlins
    def _purlin_positions(self) -> list[float]:
        """Local horizontal positions (from the eave column centre) of the purlins on one slope."""
        y_first = self.y_face + self.ep.thickness + 200
        y_last = self.span / 2 - self.ep_apex.thickness - 200
        spacing = self.res.forces.get("purlin_spacing", self.spec.purlin_spacing) * self.cos
        n = max(2, math.ceil((y_last - y_first) / spacing) + 1)
        return [y_first + (y_last - y_first) * k / (n - 1) for k in range(n)]

    def purlins(self) -> None:
        m, res, r = self.m, self.res, self.rafter
        pp: Profile = res.profiles["purlin"]
        n_x = len(self.xs)
        gauge = floor5(pp.b - 2 * max(1.25 * PURLIN_BOLT + 2, 22.0))
        for side in (0, 1):
            up = self.roof_normal(side)
            for yl in self._purlin_positions():
                y = self.Y(side, yl)
                base_z = self.z_top(yl)
                for i in range(n_x - 1):
                    x0 = self.xs[i] + 5 if i > 0 else self.xs[0] - r.b / 2 + 10
                    x1 = self.xs[i + 1] - 5 if i + 1 < n_x - 1 else self.xs[-1] + r.b / 2 - 10
                    a = Vec3(x0, y, base_z) + up * (pp.h / 2)
                    b = Vec3(x1, y, base_z) + up * (pp.h / 2)
                    pur = m.member("purlin", "PURLIN", pp, a, b, up, self.mat, CLS["purlin"], "PU")
                    for frame_i, at in ((i, self.xs[i] + 50), (i + 1, self.xs[i + 1] - 50)):
                        raf = self._rafter_at(frame_i, side, y)
                        conn = m.connection("purlin_seat", f"중도리 고정 2-M{PURLIN_BOLT}", [raf, pur]).uid
                        origin = Vec3(at, y, base_z) + up * ((pp.tf - r.tf) / 2)
                        m.bolt(origin, X, up, [0.0], [-gauge / 2, gauge / 2], PURLIN_BOLT, pp.tf + r.tf, [pur, raf], site=True,
                               connection=conn)

    # ------------------------------------------------------------ side walls
    def _girt_levels(self, top: float) -> list[float]:
        sp = self.spec.girt_spacing
        levels = []
        z = 1200.0
        while z <= top - 400:
            levels.append(z)
            z += sp
        return levels

    def side_walls(self) -> None:
        m, res = self.m, self.res
        gp: Profile = res.profiles["girt"]
        p = self.column
        n_x = len(self.xs)
        gauge = floor5(gp.b - 2 * max(1.25 * GIRT_BOLT + 2, 22.0))
        top = self.z_top(-p.h / 2) - 150
        for side in (0, 1):
            s = self.sgn(side)
            out = Vec3(0, -s, 0)
            y_face = self.Y(side, -p.h / 2)  # outer flange face
            for z in self._girt_levels(top):
                for i in range(n_x - 1):
                    x0 = self.xs[i] + 5 if i > 0 else self.xs[0] - p.b / 2 + 10
                    x1 = self.xs[i + 1] - 5 if i + 1 < n_x - 1 else self.xs[-1] + p.b / 2 - 10
                    yc = y_face - s * gp.h / 2
                    girt = m.member("girt", "GIRT", gp, Vec3(x0, yc, z), Vec3(x1, yc, z), out, self.mat, CLS["girt"], "GT")
                    for frame_i, at in ((i, self.xs[i] + 50), (i + 1, self.xs[i + 1] - 50)):
                        col = self.cols[(frame_i, 0 if side == 0 else len(self.y_cols) - 1)]
                        conn = m.connection("girt_seat", f"띠장 고정 2-M{GIRT_BOLT}", [col.part, girt]).uid
                        origin = Vec3(at, y_face + s * (p.tf - gp.tf) / 2, z)
                        m.bolt(origin, X, out, [0.0], [-gauge / 2, gauge / 2], GIRT_BOLT, gp.tf + p.tf, [girt, col.part], site=True,
                               connection=conn)

    def eave_struts(self) -> None:
        m, res = self.m, self.res
        sp: Profile = res.profiles["eave_strut"]
        z_lo, z_hi = self.strut_z
        top = z_hi - 20
        if top - sp.h < z_lo + 20:  # not enough room between the knee stiffeners: hang below
            top = z_lo - 30
        zc = top - sp.h / 2
        self.strut_bottom = top - sp.h
        vu = max(20.0, res.forces.get("f_long", 50.0) * 0.3)
        for side in (0, 1):
            j = 0 if side == 0 else len(self.y_cols) - 1
            y = self.y_cols[j]
            for i in range(len(self.xs) - 1):
                ca, cb = self.cols[(i, j)], self.cols[(i + 1, j)]
                x0 = self.xs[i] + ca.profile.tw / 2 + SETBACK
                x1 = self.xs[i + 1] - cb.profile.tw / 2 - SETBACK
                strut = m.member("strut", "EAVE_STRUT", sp, Vec3(x0, y, zc), Vec3(x1, y, zc), Z, self.mat, CLS["strut"], "ST")
                zone = (-sp.h / 2 + sp.tf + sp.r + 3, sp.h / 2 - sp.tf - sp.r - 3)
                tab = design_shear_tab(vu, sp, self.fy, self.fu, self.bolt_d, zone[1] - zone[0])
                for col, at_start in ((ca, True), (cb, False)):
                    shear_tab_connection(m, col.part, BeamEnd(strut, sp, at_start), SETBACK, tab, zone, self.mat, "strut_tab",
                                         f"처마 스트럿 전단탭 {sp.name}")

    # ------------------------------------------------------------ rod bracing
    def _fin(self, key: tuple, host: Part, origin: Vec3, u: Vec3, v: Vec3, weld_u: float, t_fin: float, conn: str) -> dict:
        """Register a fin plate (built later from all tab footprints). Plane: origin + u·a + v·b; welded along a = weld_u."""
        if key not in self.fins:
            self.fins[key] = dict(host=host, origin=origin, u=u, v=v, weld=weld_u, t=t_fin, pts=[], bolts=[], conn=conn)
        return self.fins[key]

    def rod_bracing(self) -> None:
        res = self.res
        n_bays = len(self.xs) - 1
        bays = res.braced_bays.get("portal") or braced_bay_indices(n_bays, "ends" if n_bays >= 4 else "auto")
        wall_rod: Profile = res.profiles["rod_wall"]
        roof_rod: Profile = res.profiles["rod_roof"]
        p = self.column
        # ---- wall bracing (in the column-centre plane of each side wall, fins on the column web)
        z_top_node = min(self.strut_z[0], getattr(self, "strut_bottom", self.strut_z[0])) - 160
        z_bot_node = 450.0
        for side in (0, 1):
            j = 0 if side == 0 else len(self.y_cols) - 1
            y = self.y_cols[j]
            for b in bays:
                nodes = {}
                for k, i in enumerate((b, b + 1)):
                    col = self.cols[(i, j)]
                    dir_in = 1.0 if k == 0 else -1.0
                    for zn in (z_bot_node, z_top_node):
                        key = ("wall", i, j, round(zn), dir_in)
                        fin = self._fin(key, col.part, Vec3(self.xs[i], y, zn), X * dir_in, Z, p.tw / 2, 12.0, "")
                        nodes[(k, zn)] = (Vec3(self.xs[i] + dir_in * (p.b / 2 + 70), y, zn), fin)
                self._rod(nodes[(0, z_bot_node)], nodes[(1, z_top_node)], wall_rod, Y, +1, "벽 가새")
                self._rod(nodes[(1, z_bot_node)], nodes[(0, z_top_node)], wall_rod, Y, -1, "벽 가새")
        # ---- roof bracing (plane through the rafter axes, fins on the rafter webs)
        panels = int(res.forces.get("roof_panels", 2))
        y_a = self.y_r0 + self.haunch_len + 300
        y_b = self.span / 2 - self.ep_apex.thickness - 400
        ideal = [y_a + (y_b - y_a) * k / panels for k in range(panels + 1)]
        purl = [yp for yp in self._purlin_positions() if y_a - 400 <= yp <= y_b + 400]
        node_ys = sorted({min(purl, key=lambda yp: abs(yp - yi)) for yi in ideal}) if len(purl) > panels else ideal
        panels = len(node_ys) - 1
        r = self.rafter
        for side in (0, 1):
            d = self.slope_dir(side)
            n = self.roof_normal(side)
            for b in bays:
                pts = {}
                for k, i in enumerate((b, b + 1)):
                    dir_in = 1.0 if k == 0 else -1.0
                    for yl in node_ys:
                        raf = self._rafter_at(i, side, self.Y(side, yl))
                        o = Vec3(self.xs[i], self.Y(side, yl), self.z_axis(yl))
                        key = ("roof", i, side, round(yl), dir_in)
                        fin = self._fin(key, raf, o, X * dir_in, d, r.tw / 2, 12.0, "")
                        pts[(k, round(yl))] = (o + X * (dir_in * (r.b / 2 + 70)), fin)
                for q in range(panels):
                    ya, yb = round(node_ys[q]), round(node_ys[q + 1])
                    self._rod(pts[(0, ya)], pts[(1, yb)], roof_rod, n, +1, "지붕 가새")
                    self._rod(pts[(1, ya)], pts[(0, yb)], roof_rod, n, -1, "지붕 가새")
        self._build_fins()

    def _rod(self, a: tuple, b: tuple, rod: Profile, normal: Vec3, face: int, label: str) -> None:
        """Rod from node a to node b: tabs lapped on opposite faces of the fins, turnbuckle at 1/3 length."""
        m = self.m
        (pa, fa), (pb, fb) = a, b
        t_fin = fa["t"]
        d_rod = rod.h
        t_tab = plate_thickness(max(9.0, d_rod + 2, d_rod + 4 - t_fin))  # rod clears the fin; crossing rods clear each other
        off = normal * (face * (t_fin / 2 + t_tab / 2))
        axis = (pb - pa).unit()
        bolt_d = 20 if d_rod <= 24 else 22 if d_rod <= 30 else 24
        bolt = BOLTS[bolt_d]
        # tab bolts develop the rod's design tension (slip-critical, one shear plane)
        n_b = max(2, math.ceil(tension_capacity(rod, self.fy, self.fu, threaded=True) / bolt.slip_kn - 1e-6))
        tab_len = bolt.edge * 2 + bolt.pitch * (n_b - 1) + 60
        w_tab = max(2.0 * bolt.edge, 3 * d_rod)
        conn = m.connection("rod_brace", f"{label} {rod.name} + 턴버클, 탭 PL-{t_tab:g}, {n_b}-M{bolt_d}", [fa["host"], fb["host"]]).uid
        side_vec = normal.cross(axis).unit()
        tabs = []
        for node, fin, sgn in ((pa, fa, 1.0), (pb, fb, -1.0)):
            dirv = axis * sgn
            start = node + off
            tf = Frame(start, dirv, side_vec, dirv.cross(side_vec).unit())
            tab = m.plate("rod_tab", "ROD_TAB", tf, rect(-40, tab_len - 40, -w_tab / 2, w_tab / 2), t_tab, self.mat, CLS["rod"], "rt", "RB",
                          connection=conn)
            tabs.append(tab)
            xs = [bolt.edge - 40 + k * bolt.pitch for k in range(n_b)]
            centre = node + normal * (face * (t_tab / 2)) + dirv * ((xs[0] + xs[-1]) / 2)
            m.bolt(centre, dirv, normal * face, [x - (xs[0] + xs[-1]) / 2 for x in xs], [0.0], bolt_d, t_fin + t_tab, [tab],
                   site=True, connection=conn)
            fin["bolts"].append((m.bolts[-1], node, dirv, xs, w_tab))
            # fin footprint: tab overlap region (+ margins), in fin plane coordinates
            for s_ in (-40 - 20, tab_len - 40 + 20):
                for w in (-w_tab / 2 - 25, w_tab / 2 + 25):
                    q = node + dirv * s_ + side_vec * w
                    rel = q - fin["origin"]
                    fin["pts"].append((rel.dot(fin["u"]), rel.dot(fin["v"])))
        # rod pieces with turnbuckle (body length 6d at 1/3 of the length)
        a0 = pa + off + axis * (tab_len - 40)
        b0 = pb + off - axis * (tab_len - 40)
        L = (b0 - a0).length()
        tb_len = max(150.0, 6 * d_rod)
        t_mid = a0 + axis * (L / 3)
        tb0, tb1 = t_mid - axis * (tb_len / 2), t_mid + axis * (tb_len / 2)
        engage = 1.5 * d_rod
        r1 = m.member("rod", "ROD", rod, a0, tb0 + axis * engage, side_vec, self.mat, CLS["rod"], "RB")
        r2 = m.member("rod", "ROD", rod, tb1 - axis * engage, b0, side_vec, self.mat, CLS["rod"], "RB")
        body = round_bar(min(60, round(1.8 * d_rod / 2) * 2))
        tbk = m.member("turnbuckle", "TURNBUCKLE", body, tb0, tb1, side_vec, "SS275", CLS["rod"], "TB", connection=conn)
        m.weld(tabs[0], r1, max(6.0, d_rod * 0.4), math.pi * d_rod, shop=True, kind="cjp", connection=conn)
        m.weld(tabs[1], r2, max(6.0, d_rod * 0.4), math.pi * d_rod, shop=True, kind="cjp", connection=conn)
        _ = tbk

    def _build_fins(self) -> None:
        m = self.m
        for key, fin in self.fins.items():
            if not fin["pts"]:
                continue
            pts = list(fin["pts"])
            for a, b in list(pts):
                pts.append((fin["weld"], b))
            poly = convex_hull(pts)
            poly = clip_halfplane(poly, (-1.0, 0.0), -fin["weld"])
            frame = Frame(fin["origin"], fin["u"], fin["v"], fin["u"].cross(fin["v"]).unit())
            conn = m.connection("rod_fin", "가새 핀플레이트(용접)", [fin["host"]]).uid
            plate = m.plate("fin_plate", "FIN_PLATE", frame, tidy_convex([(round(a), round(b)) for a, b in poly]), fin["t"], self.mat, CLS["plate"], "fp",
                            "FP", connection=conn)
            vs = [b for a, b in poly if abs(a - fin["weld"]) < 1]
            m.weld(fin["host"], plate, 8, (max(vs) - min(vs)) if vs else 100, shop=True, connection=conn)
            for group, *_ in fin["bolts"]:
                group.parts.append(plate.uid)

    # ------------------------------------------------------------ gables
    def gable(self, gi: int) -> None:
        m, res, spec = self.m, self.res, self.spec
        wc: Profile = res.profiles["wind_column"]
        gp: Profile = res.profiles["girt"]
        x0 = self.xs[gi]
        out = -1.0 if gi == 0 else 1.0  # outward along X
        n_wc = max(0, round(self.span / res.forces.get("wind_column_spacing", 6000.0)) - 1)
        ys = [self.span * k / (n_wc + 1) for k in range(1, n_wc + 1)]
        ys = [y for y in ys if all(abs(y - yc) > 1000 for yc in self.y_cols)]
        clear_apex = self.ep_apex.thickness + wc.b / 2 + 60  # keep the post and its fin off the apex end plates
        ys = [(self.span / 2 - clear_apex if abs(y - self.span / 2) < clear_apex else y) for y in ys]
        ys = [y for y in ys if min(y, self.span - y) - wc.b / 2 > self.y_r0 + self.haunch_len + 150]
        p = self.column
        bp = design_base_plate(30.0, 10.0, 0.0, wc, self.fy, spec.concrete_fc, False)
        # inner face plane of the gable girts: outside the post flanges, corner column and knee end plates
        x_e = x0 + out * max(wc.h / 2, p.b / 2 + 12, self.ep.width / 2 + 12, self.ep_apex.width / 2 + 12)
        e_bolt = 1.25 * GIRT_BOLT + 2
        off = max(5 + e_bolt, min(45.0, wc.b / 2 - e_bolt))  # girt-end bolt offset from the post centre
        posts: list[tuple[float, ColumnInfo | None]] = []
        for y in ys:
            z_top = min(self.z_bot_global(y - wc.b / 2), self.z_bot_global(y + wc.b / 2)) - 25
            col = m.member("wind_column", "WIND_COLUMN", wc, Vec3(x0, y, bp.thickness), Vec3(x0, y, z_top), X, self.mat,
                           CLS["wind_column"], "WC", grid=f"{m.grid_x[gi][0]}/{y:.0f}")
            info = ColumnInfo(col, wc, Vec3(x0, y, 0), X, Y, bp.thickness, z_top)
            base_plate(m, info, bp, self.mat, False)
            self._wind_column_head(gi, info)
            posts.append((y, info))
        # gable girts between supports: corner column (y=0) … wind columns … corner column (y=span)
        supports: list[tuple[float, ColumnInfo | None]] = [(0.0, None)] + posts + [(self.span, None)]
        gauge = floor5(gp.b - 2 * max(1.25 * GIRT_BOLT + 2, 22.0))
        xc = x_e + out * gp.h / 2
        seats: dict[tuple[int, float], Part] = {}
        packs: dict[tuple[str, float], Part] = {}
        for k in range(len(supports) - 1):
            (ya, ia), (yb, ib) = supports[k], supports[k + 1]
            top = min(self._support_top(ya, ia), self._support_top(yb, ib))
            for z in self._girt_levels(top):
                y0 = ya + 5 if ia is not None else ya - p.h / 2 + 15
                y1 = yb - 5 if ib is not None else yb + p.h / 2 - 15
                girt = m.member("girt", "GIRT", gp, Vec3(xc, y0, z), Vec3(xc, y1, z), X * out, self.mat, CLS["girt"], "GT")
                for y_s, info, at in ((ya, ia, ya + off if ia is not None else ya), (yb, ib, yb - off if ib is not None else yb)):
                    if info is not None:
                        host = info.part
                        pack = (x0 + out * wc.h / 2) - x_e
                        parts = [girt, host]
                        if abs(pack) >= 2:
                            pkey = (host.uid, z)
                            if pkey not in packs:  # one pack per post and girt level, under both girt ends
                                ff = Frame(Vec3(x_e - out * abs(pack) / 2, y_s, z), Y, Z, X)
                                packs[pkey] = m.plate("filler", "PACK_PLATE", ff, rect(-wc.b / 2, wc.b / 2, -gp.b / 2, gp.b / 2), abs(pack),
                                                      self.mat, CLS["plate"], "f", "F")
                            parts.append(packs[pkey])
                        grip = gp.tf + wc.tf + abs(pack)
                        origin = Vec3(x_e + out * (gp.tf - abs(pack) - wc.tf) / 2, at, z)
                    else:
                        skey = (0 if y_s < self.span / 2 else 1, z)
                        corner_j = 0 if y_s < self.span / 2 else len(self.y_cols) - 1
                        col = self.cols[(gi, corner_j)]
                        t_seat = abs((x0 + out * p.b / 2) - x_e)
                        if skey not in seats:
                            sf = Frame(Vec3(x_e - out * t_seat / 2, y_s, z), Y, Z, X)
                            seat = m.plate("seat_plate", "GIRT_SEAT", sf, rect(-p.h / 2, p.h / 2, -gp.b / 2 - 30, gp.b / 2 + 30), t_seat,
                                           self.mat, CLS["plate"], "sp", "SP")
                            m.weld(col.part, seat, 6, 2 * (gp.b + 60), shop=True)
                            seats[skey] = seat
                        host = seats[skey]
                        parts = [girt, host]
                        grip = gp.tf + t_seat
                        origin = Vec3(x_e + out * (gp.tf - t_seat) / 2, at, z)
                    conn = m.connection("girt_seat", f"박공 띠장 고정 2-M{GIRT_BOLT}", [host, girt]).uid
                    m.bolt(origin, Y, X * out, [0.0], [-gauge / 2, gauge / 2], GIRT_BOLT, grip, parts, site=True, connection=conn)

    def _support_top(self, y: float, info: ColumnInfo | None) -> float:
        if info is None:
            return self.z_top(-self.column.h / 2) - 150
        return info.z1 - 200

    def _wind_column_head(self, gi: int, info: ColumnInfo) -> None:
        """Fin plate under the rafter, two bolts in vertical slots (rafter deflection allowed)."""
        m = self.m
        wc = info.profile
        y = info.center.y
        side = 0 if y < self.span / 2 else 1
        raf = self._rafter_at(gi, side, y)
        bolt_d = self.bolt_d or 20
        bolt = BOLTS[bolt_d]
        t = plate_thickness(max(12.0, wc.tw))
        z_r = self.z_bot_global(y)
        z_b1 = info.z1 - bolt.edge - 20
        z_b2 = z_b1 - bolt.pitch
        bottom = z_b2 - bolt.edge
        half_w = bolt.edge
        fy_ = y + wc.tw / 2 + t / 2
        f = local_frame(Vec3(info.center.x, fy_, 0.0), X, Z)
        z_top_fin = min(self.z_bot_global(fy_ - t / 2), self.z_bot_global(fy_ + t / 2))
        conn = m.connection("wind_column_head", f"박공 샛기둥 두부 핀플레이트 PL-{t:g}, 2-M{bolt_d} 장공", [raf, info.part]).uid
        fin = m.plate("fin_plate", "FIN_PLATE", f, rect(-half_w, half_w, bottom, z_top_fin), t, self.mat, CLS["plate"], "fp", "FP",
                      connection=conn)
        m.weld(raf, fin, 8, 2 * half_w, shop=True, connection=conn)
        _ = z_r
        centre = Vec3(info.center.x, y + t / 2, (z_b1 + z_b2) / 2)
        m.bolt(centre, Z, Y, [-bolt.pitch / 2, bolt.pitch / 2], [0.0], bolt_d, wc.tw + t, [info.part, fin], site=True, connection=conn,
               slotted=True)


def build_portal_frame(res: DesignResult) -> SteelModel:
    return PortalBuilder(res).build()
