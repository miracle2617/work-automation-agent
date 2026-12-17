"""Multi-storey braced / moment frame builder.

Layout conventions
- Grid numbers along X (1, 2, …), letters along Y (A, B, …); Z up; level = top of steel (TOS).
- Columns: H sections with depth along X → X beams frame into flanges, Y beams into the web.
- Base plate underside at z = 0; columns start on the plate.
- Perimeter frames carry the bracing (X frames on grid A and the last letter, Y frames on the first and
  last number line). Moment frames (bracing="none"): X grid beams with extended end plates; Y frames braced.
"""

from __future__ import annotations

import math

from agent.tekla.builder.common import (
    CLS,
    SETBACK,
    BeamEnd,
    BraceEndGeom,
    ColumnInfo,
    JointGeom,
    Plane2,
    base_plate,
    beam_web_stiffeners,
    build_gusset,
    cap_plate,
    column_splice,
    end_plate_connection,
    shear_tab_connection,
    solve_joint,
)
from agent.tekla.catalog import Profile, plate_thickness, steel
from agent.tekla.design import (
    DesignResult,
    braced_bay_indices,
    design_base_plate,
    design_brace_end,
    design_column_splice,
    design_end_plate,
    design_shear_tab,
    infill_count,
)
from agent.tekla.geometry import X, Y, Z, Vec3
from agent.tekla.model import Part, SteelModel


def grid_letter(j: int) -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return letters[j] if j < len(letters) else letters[j // len(letters) - 1] + letters[j % len(letters)]


def level_names(n_st: int) -> list[str]:
    return ["1FL"] + [f"{k + 1}FL" for k in range(1, n_st)] + ["RFL"]


def _web_zone(p: Profile, margin: float = 5.0) -> tuple[float, float]:
    return (-p.h / 2 + p.tf + p.r + margin, p.h / 2 - p.tf - p.r - margin)


def _free_zone(zone: tuple[float, float], bands: list[tuple[float, float]]) -> tuple[float, float]:
    """Largest sub-interval of zone not overlapping any band (bands expanded by 10 mm)."""
    pieces = [zone]
    for b0, b1 in bands:
        b0, b1 = b0 - 10, b1 + 10
        nxt = []
        for a0, a1 in pieces:
            if b1 <= a0 or b0 >= a1:
                nxt.append((a0, a1))
                continue
            if b0 > a0:
                nxt.append((a0, b0))
            if b1 < a1:
                nxt.append((b1, a1))
        pieces = nxt
    return max(pieces, key=lambda ab: ab[1] - ab[0]) if pieces else zone


class BracedFrameBuilder:
    def __init__(self, res: DesignResult) -> None:
        self.res = res
        self.spec = spec = res.spec
        grade = steel(spec.steel_grade)
        self.mat = grade.name
        self.fy, self.fu = grade.fy, grade.fu
        self.bolt_d = spec.bolt_diameter
        self.model = SteelModel(spec.name)
        self.xs = [0.0]
        for s in spec.spans_x:
            self.xs.append(self.xs[-1] + s)
        self.ys = [0.0]
        for s in spec.spans_y:
            self.ys.append(self.ys[-1] + s)
        self.zl = [0.0]
        for h in spec.story_heights:
            self.zl.append(self.zl[-1] + h)
        self.nx, self.ny, self.n_st = len(spec.spans_x), len(spec.spans_y), spec.n_stories
        self.sec_x = res.forces.get("secondary_dir_x", 1.0) >= 0.5
        self.moment_x = res.systems.get("x") == "omf"
        self.cols: dict[tuple[int, int], list[ColumnInfo]] = {}
        self.base_plates: dict[tuple[int, int], Part] = {}
        self.base_tp: dict[tuple[int, int], float] = {}
        self.base_ribs: dict[tuple[int, int], list[Part]] = {}
        # beams on grid lines: (axis, line, bay, level) -> Part
        self.grid_beams: dict[tuple[str, int, int, int], Part] = {}
        self._tab_cache: dict[tuple, object] = {}
        m = self.model
        m.grid_x = [(str(i + 1), x) for i, x in enumerate(self.xs)]
        m.grid_y = [(grid_letter(j), y) for j, y in enumerate(self.ys)]
        m.levels = list(zip(level_names(self.n_st), self.zl))

    # ------------------------------------------------------------ helpers
    def category(self, i: int, j: int) -> str:
        ex, ey = i in (0, self.nx), j in (0, self.ny)
        return "corner" if ex and ey else "edge" if ex or ey else "interior"

    def col_at(self, i: int, j: int, z: float) -> ColumnInfo:
        pieces = self.cols[(i, j)]
        for c in pieces:
            if c.z0 - 1 <= z <= c.z1 + 1:
                return c
        return min(pieces, key=lambda c: min(abs(z - c.z0), abs(z - c.z1)))

    def tag(self, k: int) -> str:
        return "roof" if k == self.n_st else "floor"

    def tab(self, vu: float, prof: Profile, clear: float):
        key = (round(vu), prof.name, round(clear))
        if key not in self._tab_cache:
            self._tab_cache[key] = design_shear_tab(vu, prof, self.fy, self.fu, self.bolt_d, clear)
        return self._tab_cache[key]

    def grid_beam_key(self, axis: str, k: int) -> str:
        if axis == "x":
            base = "gridbeam" if self.sec_x else "girder"
        else:
            base = "girder" if self.sec_x else "gridbeam"
        return f"{base}_{self.tag(k)}"

    # ------------------------------------------------------------ build
    def build(self) -> SteelModel:
        self.columns()
        for k in range(1, self.n_st + 1):
            self.x_grid_beams(k)
            self.y_grid_beams(k)
            self.infill_beams(k)
        self.bracing()
        return self.model

    # ------------------------------------------------------------ columns
    def columns(self) -> None:
        spec, res, m = self.spec, self.res, self.model
        tiers = res.column_tiers
        fixed = spec.base == "fixed"
        bp_cache: dict[str, object] = {}
        braced_lines_cols = set()
        for i in (0, self.nx):
            for j in range(self.ny + 1):
                braced_lines_cols.add((i, j))
        for j in (0, self.ny):
            for i in range(self.nx + 1):
                braced_lines_cols.add((i, j))
        top_extra = 0.0
        if self.moment_x:  # extended end plates at the roof need the column to reach the plate top
            key = self.grid_beam_key("x", self.n_st)
            ep = design_end_plate(res.forces.get("mf_mu_roof", 0.0), res.forces.get("mf_vu_roof", 100.0), res.profiles[key],
                                  self.fy, self.bolt_d)
            top_extra = ep.extension
        for i, x in enumerate(self.xs):
            for j, y in enumerate(self.ys):
                cat = self.category(i, j)
                prof0 = res.profiles[f"column_{cat}_0"]
                key = f"{cat}{(i, j) in braced_lines_cols}"
                if key not in bp_cache:
                    pu = res.forces.get(f"column_{cat}_0_pu", 500.0)
                    tu = 0.25 * pu if (i, j) in braced_lines_cols else 0.0
                    mu = res.forces.get("mf_mu_floor", 0.0) * 0.6 if fixed else 0.0
                    bp_cache[key] = design_base_plate(pu, tu, mu, prof0, self.fy, spec.concrete_fc, fixed)
                bp = bp_cache[key]
                pieces: list[ColumnInfo] = []
                t_cap = plate_thickness(max(16.0, 0.6 * prof0.tf))
                for t, stories in enumerate(tiers):
                    prof = res.profiles[f"column_{cat}_{t}"]
                    z0 = bp.thickness if t == 0 else self.zl[stories[0]] + 1000 + 5
                    if t < len(tiers) - 1:
                        z1 = self.zl[tiers[t + 1][0]] + 1000 - 5
                    else:
                        t_cap = plate_thickness(max(16.0, 0.6 * prof.tf))
                        z1 = self.zl[-1] + top_extra - (0.0 if top_extra else t_cap)
                    name = f"{m.grid_x[i][0]}-{m.grid_y[j][0]}"
                    part = m.member("column", "COLUMN", prof, Vec3(x, y, z0), Vec3(x, y, z1), X, self.mat, CLS["column"], "C",
                                    grid=name, level=f"{stories[0] + 1}F~{stories[-1] + 1}F")
                    pieces.append(ColumnInfo(part, prof, Vec3(x, y, 0), X, Y, z0, z1))
                self.cols[(i, j)] = pieces
                bparts = base_plate(m, pieces[0], bp, self.mat, fixed)
                self.base_plates[(i, j)] = bparts[0]
                self.base_ribs[(i, j)] = [b for b in bparts if b.name == "BASE_RIB"]
                self.base_tp[(i, j)] = bp.thickness
                cap_plate(m, pieces[-1], pieces[-1].z1, t_cap, self.mat)
                for t in range(1, len(pieces)):
                    lower, upper = pieces[t - 1], pieces[t]
                    sp = design_column_splice(upper.profile, self.fy, self.bolt_d)
                    column_splice(m, lower, upper, (lower.z1 + upper.z0) / 2, sp, self.mat)

    # ------------------------------------------------------------ X grid beams (into column flanges)
    def x_grid_beams(self, k: int) -> None:
        res, m = self.res, self.model
        key = self.grid_beam_key("x", k)
        prof = res.profiles[key]
        vu = res.forces.get(f"{key}_vu", 100.0)
        z = self.zl[k]
        role = "girder" if key.startswith("girder") or self.moment_x else "beam"
        for j, y in enumerate(self.ys):
            for i in range(self.nx):
                ca, cb = self.col_at(i, j, z - 100), self.col_at(i + 1, j, z - 100)
                xa = self.xs[i] + ca.profile.h / 2
                xb = self.xs[i + 1] - cb.profile.h / 2
                ep = None
                if self.moment_x:
                    tag = self.tag(k)
                    ep = design_end_plate(res.forces.get(f"mf_mu_{tag}", 0.0), res.forces.get(f"mf_vu_{tag}", vu), prof, self.fy,
                                          self.bolt_d)
                    x0, x1 = xa + ep.thickness, xb - ep.thickness
                else:
                    x0, x1 = xa + SETBACK, xb - SETBACK
                zc = z - prof.h / 2
                beam = m.member(role, "GIRDER" if role == "girder" else "BEAM", prof, Vec3(x0, y, zc), Vec3(x1, y, zc), Z, self.mat,
                                CLS[role], "G", level=m.levels[k][0], grid=f"{m.grid_y[j][0]}/{m.grid_x[i][0]}-{m.grid_x[i + 1][0]}")
                self.grid_beams[("x", j, i, k)] = beam
                for col, at_start in ((ca, True), (cb, False)):
                    end = BeamEnd(beam, prof, at_start)
                    if ep is not None:
                        end_plate_connection(m, col, end, ep, self.mat)
                    else:
                        zone = _web_zone(prof)
                        tab = self.tab(vu, prof, zone[1] - zone[0])
                        shear_tab_connection(m, col.part, end, SETBACK, tab, zone, self.mat, "shear_tab",
                                             f"보-기둥 강축 전단접합 {prof.name} → {col.profile.name}")

    # ------------------------------------------------------------ Y grid beams (into column webs)
    def y_grid_beams(self, k: int) -> None:
        res, m = self.res, self.model
        key = self.grid_beam_key("y", k)
        prof = res.profiles[key]
        vu = res.forces.get(f"{key}_vu", 100.0)
        z = self.zl[k]
        role = "girder" if key.startswith("girder") else "beam"
        px = res.profiles[self.grid_beam_key("x", k)]
        x_half = px.b / 2 + (15 if self.moment_x else 0)  # end plates are 30 mm wider than the flange

        def start_offset(col: ColumnInfo) -> float:
            off = col.profile.b / 2
            if prof.b / 2 > col.profile.h / 2 - 1:  # Y beam flange would reach the X beam ends
                off = max(off, x_half)
            return off + 15

        for i, x in enumerate(self.xs):
            for j in range(self.ny):
                ca, cb = self.col_at(i, j, z - 100), self.col_at(i, j + 1, z - 100)
                ya = self.ys[j] + start_offset(ca)
                yb = self.ys[j + 1] - start_offset(cb)
                zc = z - prof.h / 2
                beam = m.member(role, "GIRDER" if role == "girder" else "BEAM", prof, Vec3(x, ya, zc), Vec3(x, yb, zc), Z, self.mat,
                                CLS[role], "G", level=m.levels[k][0], grid=f"{m.grid_x[i][0]}/{m.grid_y[j][0]}-{m.grid_y[j + 1][0]}")
                self.grid_beams[("y", i, j, k)] = beam
                for col, at_start in ((ca, True), (cb, False)):
                    end = BeamEnd(beam, prof, at_start)
                    face_dist = start_offset(col) - col.profile.tw / 2
                    bands = [(b0 - zc, b1 - zc) for b0, b1 in col.stiffeners]
                    zone = _free_zone(_web_zone(prof), bands)
                    tab = self.tab(vu, prof, zone[1] - zone[0])
                    shear_tab_connection(m, col.part, end, face_dist, tab, zone, self.mat, "extended_shear_tab",
                                         f"보-기둥 약축 확장 전단탭 {prof.name} → {col.profile.name}")

    # ------------------------------------------------------------ infill (secondary) beams
    def infill_beams(self, k: int) -> None:
        res, m, spec = self.res, self.model, self.spec
        tag = self.tag(k)
        prof = res.profiles[f"beam_{tag}"]
        vu = res.forces.get(f"beam_{tag}_vu", 80.0)
        z = self.zl[k]
        zc = z - prof.h / 2
        if self.sec_x:
            perp, along, axis_g = self.ys, self.xs, "y"
        else:
            perp, along, axis_g = self.xs, self.ys, "x"
        for b in range(len(perp) - 1):
            span = perp[b + 1] - perp[b]
            n_inf = infill_count(span, spec.secondary_beam_spacing)
            for mm in range(n_inf):
                pos = perp[b] + span * (mm + 1) / (n_inf + 1)
                for a in range(len(along) - 1):
                    ga = self.grid_beams[(axis_g, a, b, k)]
                    gb = self.grid_beams[(axis_g, a + 1, b, k)]
                    gp = ga.profile
                    assert gp is not None
                    a0 = along[a] + gp.tw / 2 + SETBACK
                    a1 = along[a + 1] - gb.profile.tw / 2 - SETBACK  # type: ignore[union-attr]
                    if self.sec_x:
                        s, e = Vec3(a0, pos, zc), Vec3(a1, pos, zc)
                    else:
                        s, e = Vec3(pos, a0, zc), Vec3(pos, a1, zc)
                    beam = m.member("beam", "BEAM", prof, s, e, Z, self.mat, CLS["beam"], "B", level=m.levels[k][0])
                    length = beam.axis_length
                    for g, at_start in ((ga, True), (gb, False)):
                        gpr = g.profile
                        assert gpr is not None
                        cope_len = max(0.0, gpr.b / 2 - gpr.tw / 2 - SETBACK) + 15
                        cope_top = max(25.0, gpr.tf + gpr.r + 10)
                        bottom_limit = gpr.h - gpr.tf - gpr.r - 10
                        cope_bot = prof.h - bottom_limit if prof.h > bottom_limit else 0.0
                        x0, x1 = (-1.0, cope_len) if at_start else (length - cope_len, length + 1.0)
                        beam.copes.append((x0, x1, prof.h / 2 - cope_top, prof.h / 2 + 1.0))
                        if cope_bot > 0:
                            beam.copes.append((x0, x1, -prof.h / 2 - 1.0, -prof.h / 2 + cope_bot))
                        lo = -prof.h / 2 + max(cope_bot, prof.tf + prof.r) + 10
                        hi = prof.h / 2 - cope_top - 10
                        g_lo = prof.h / 2 - gpr.h + gpr.tf + gpr.r + 5
                        g_hi = prof.h / 2 - gpr.tf - gpr.r - 5
                        zone = (max(lo, g_lo), min(hi, g_hi))
                        tab = self.tab(vu, prof, zone[1] - zone[0])
                        shear_tab_connection(m, g, BeamEnd(beam, prof, at_start), SETBACK, tab, zone, self.mat, "beam_to_girder",
                                             f"작은보-큰보 전단접합(따내기) {prof.name} → {gpr.name}")

    # ------------------------------------------------------------ bracing
    def bracing(self) -> None:
        res, spec = self.res, self.spec
        btype = res.brace_type
        frames: list[tuple[str, int]] = []
        if res.systems.get("x", "").startswith("ocbf"):
            frames += [("x", 0), ("x", self.ny)]
        if res.systems.get("y", "").startswith("ocbf"):
            frames += [("y", 0), ("y", self.nx)]
        if not frames or not btype:
            return
        joints: dict[tuple, JointGeom] = {}
        lines: list[dict] = []
        for axis, line in frames:
            if axis == "x":
                plane = Plane2(Vec3(0, self.ys[line], 0), X, Z)
                us = self.xs
                col_ij = lambda a, line=line: (a, line)  # noqa: E731
            else:
                plane = Plane2(Vec3(self.xs[line], 0, 0), Y, Z)
                us = self.ys
                col_ij = lambda a, line=line: (line, a)  # noqa: E731
            n_bays = len(us) - 1
            bays = res.braced_bays.get(axis) or braced_bay_indices(n_bays, spec.braced_bays, self.n_st)
            for bay in bays:
                for s in range(self.n_st):
                    bprof = res.profiles.get(f"brace_{s}")
                    if bprof is None:
                        continue
                    be = design_brace_end(res.forces.get(f"brace_{s}", 200.0), bprof, self.fy, self.bolt_d)

                    def wp(k: int, a_idx: int | None, axis=axis, line=line, bay=bay) -> float:
                        if k == 0:
                            return 0.0
                        beam = self.grid_beams[(axis, line, bay, k)]
                        return self.zl[k] - beam.profile.h / 2  # type: ignore[union-attr]

                    def corner(a_idx: int, k: int, above: bool, plane=plane, us=us, axis=axis, line=line, bay=bay, col_ij=col_ij) -> tuple:
                        u = us[a_idx]
                        sgn = 1.0 if a_idx == bay else -1.0  # direction from column into the bay
                        key = (axis, line, a_idx, bay, k, "above" if above else "below")
                        if key not in joints:
                            ij = col_ij(a_idx)
                            zj = self.zl[k] + (200 if above else -200)
                            col = self.col_at(ij[0], ij[1], max(zj, 1.0))
                            cp = col.profile
                            wu, cu = (cp.h / 2, cp.h / 2) if axis == "x" else (cp.tw / 2, cp.b / 2)
                            clear = [((sgn, 0.0), sgn * u + cu)]
                            welds = [((sgn, 0.0), sgn * u + wu, col.part, True)]
                            if k == 0:
                                tpb = self.base_tp[ij]
                                clear.append(((0.0, 1.0), tpb))
                                welds.append(((0.0, 1.0), tpb, self.base_plates[ij], True))
                            else:
                                beam = self.grid_beams[(axis, line, bay, k)]
                                hb = beam.profile.h  # type: ignore[union-attr]
                                if above:
                                    clear.append(((0.0, 1.0), self.zl[k]))
                                    welds.append(((0.0, 1.0), self.zl[k], beam, False))
                                else:
                                    clear.append(((0.0, -1.0), -(self.zl[k] - hb)))
                                    welds.append(((0.0, -1.0), -(self.zl[k] - hb), beam, False))
                            joints[key] = JointGeom(plane, (u, wp(k, a_idx)), [], clear, welds)
                        return key

                    a_l, a_r = bay, bay + 1
                    k0, k1 = s, s + 1
                    if btype == "v":
                        apex_key = (axis, line, bay, k1, "apex")
                        if apex_key not in joints:
                            beam = self.grid_beams[(axis, line, bay, k1)]
                            hb = beam.profile.h  # type: ignore[union-attr]
                            c = -(self.zl[k1] - hb)
                            joints[apex_key] = JointGeom(plane, ((us[a_l] + us[a_r]) / 2, wp(k1, None)), [], [((0.0, -1.0), c)],
                                                         [((0.0, -1.0), c, beam, True)])
                        for a_idx in (a_l, a_r):
                            lines.append(dict(a=corner(a_idx, k0, True), b=apex_key, prof=bprof, be=be, story=s, axis=axis))
                    elif btype == "x":
                        center_key = (axis, line, bay, s, "center")
                        u_c = (us[a_l] + us[a_r]) / 2
                        v_c = (wp(k0, None) + wp(k1, None)) / 2
                        joints[center_key] = JointGeom(plane, (u_c, v_c), [], [], [])
                        for a_idx in (a_l, a_r):
                            lines.append(dict(a=corner(a_idx, k0, True), b=center_key, prof=bprof, be=be, story=s, axis=axis))
                            lines.append(dict(a=center_key, b=corner(a_idx, k1, False), prof=bprof, be=be, story=s, axis=axis))
                    else:  # single diagonal, alternating
                        lo_a, hi_a = (a_l, a_r) if s % 2 == 0 else (a_r, a_l)
                        lines.append(dict(a=corner(lo_a, k0, True), b=corner(hi_a, k1, False), prof=bprof, be=be, story=s, axis=axis))
        # register brace ends at joints
        for idx, ln in enumerate(lines):
            ja, jb = joints[ln["a"]], joints[ln["b"]]
            du, dv = jb.wp[0] - ja.wp[0], jb.wp[1] - ja.wp[1]
            L = math.hypot(du, dv)
            d = (du / L, dv / L)
            prof: Profile = ln["prof"]
            ln["ea"] = BraceEndGeom((idx, "a"), d, prof.h, ln["be"], prof.tw)
            ln["eb"] = BraceEndGeom((idx, "b"), (-d[0], -d[1]), prof.h, ln["be"], prof.tw)
            ja.ends.append(ln["ea"])
            jb.ends.append(ln["eb"])
        for j in joints.values():
            if j.ends:
                solve_joint(j)
        m = self.model
        braces: dict[tuple, Part] = {}
        for idx, ln in enumerate(lines):
            ja, jb = joints[ln["a"]], joints[ln["b"]]
            ea, eb = ln["ea"], ln["eb"]
            pl = ja.plane
            pa = pl.p(ja.wp[0] + ea.d[0] * ea.s_end, ja.wp[1] + ea.d[1] * ea.s_end)
            pb = pl.p(jb.wp[0] + eb.d[0] * eb.s_end, jb.wp[1] + eb.d[1] * eb.s_end)
            up = pl.d(-ea.d[1], ea.d[0])
            prof = ln["prof"]
            part = m.member("brace", "BRACE", prof, pa, pb, up, self.mat, CLS["brace"], "V", level=f"{ln['story'] + 1}F")
            braces[(idx, "a")] = part
            braces[(idx, "b")] = part
        for key, j in joints.items():
            if not j.ends:
                continue
            kind = key[-1]
            desc = {"above": "가새 거셋(기둥·보 하부측)", "below": "가새 거셋(기둥·보 상부측)", "apex": "역V형 가새 중앙 거셋",
                    "center": "X형 가새 교차 거셋"}[kind]
            prof_names = sorted({braces[e.key].profile.name for e in j.ends})  # type: ignore[union-attr]
            gusset = build_gusset(m, j, braces, self.mat, f"{desc} PL-{j.thickness:g}, {'/'.join(prof_names)}")
            if kind == "above" and key[4] == 0:
                self._drop_ribs_in_gusset_plane(key, j)
            if kind == "apex":
                beam = j.weld_faces[0][2]
                us_on_face = [a for a, b in j.poly if abs(-b - j.weld_faces[0][1]) < 1.0]
                if us_on_face and beam.profile is not None:
                    st = plate_thickness(max(9.0, beam.profile.tw))
                    pl = j.plane
                    for u in (min(us_on_face) + 15, max(us_on_face) - 15):
                        x_local = (pl.p(u, j.wp[1]) - beam.start).dot(beam.mframe.ex)  # type: ignore[operator]
                        beam_web_stiffeners(m, beam, x_local, st, self.mat, gusset.connection)


    def _drop_ribs_in_gusset_plane(self, key: tuple, j: JointGeom) -> None:
        """A base gusset welded to the base plate and column acts as the rib in its own plane."""
        axis, line, a_idx = key[0], key[1], key[2]
        ij = (a_idx, line) if axis == "x" else (line, a_idx)
        pl = j.plane
        n = pl.n
        into_bay = pl.u * (1.0 if a_idx == key[3] else -1.0)
        col_c = self.base_plates[ij].frame.origin  # type: ignore[union-attr]
        keep = []
        for rib in self.base_ribs.get(ij, []):
            f = rib.frame
            assert f is not None
            coplanar = abs(f.ez.dot(n)) > 0.99 and abs((f.origin - pl.origin).dot(n)) < (rib.thickness + j.thickness) / 2 + 2
            same_side = (f.origin - col_c).dot(into_bay) > 0
            if coplanar and same_side:
                self.model.remove(rib)
            else:
                keep.append(rib)
        self.base_ribs[ij] = keep


def build_braced_frame(res: DesignResult) -> SteelModel:
    return BracedFrameBuilder(res).build()
