"""IFC4 (ISO 10303-21) writer for the detailed steel model.

Written by hand (no runtime dependency): project / site / building / storeys / grid,
every part as IfcColumn, IfcBeam, IfcMember, IfcPlate or IfcMechanicalFastener with exact
swept-solid geometry (the same convex prisms the viewer and clash check use, so fittings,
copes and plate contours are preserved), parts aggregated into IfcElementAssembly
(Tekla-style shop assemblies), bolt groups as IfcMechanicalFastener with mapped bolt
assemblies (bolt + 2 washers + nut), welds as IfcFastener connecting the welded parts, materials
and property sets (mark, assembly mark, profile, length, weight, connection).
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from agent.tekla.catalog import BOLTS
from agent.tekla.geometry import Vec3
from agent.tekla.model import BoltGroup, Part, SteelModel

_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"
_NS = uuid.UUID("7d3c6e0a-5b1f-4c42-9d0e-6a7b8c9d0e1f")


def ifc_guid(key: str) -> str:
    """Deterministic IFC GlobalId (22 chars, IFC base64)."""
    n = uuid.uuid5(_NS, key).int
    chars = [_B64[(n >> 126) & 0x3]]
    for i in range(20, -1, -1):
        chars.append(_B64[(n >> (6 * i)) & 0x3F])
    return "".join(chars)


def _str(text: str) -> str:
    out = []
    for ch in text:
        o = ord(ch)
        if ch == "'":
            out.append("''")
        elif ch == "\\":
            out.append("\\\\")
        elif 32 <= o < 127:
            out.append(ch)
        elif o <= 0xFFFF:
            out.append(f"\\X2\\{o:04X}\\X0\\")
        else:
            out.append(f"\\X4\\{o:08X}\\X0\\")
    return "'" + "".join(out) + "'"


def _real(v: float) -> str:
    if abs(v) < 1e-9:
        return "0."
    s = f"{v:.6g}" if abs(v) < 1e6 else f"{v:.10g}"
    if "e" in s:
        mant, exp = s.split("e")
        if "." not in mant:
            mant += "."
        return f"{mant}E{int(exp)}"
    if "." not in s:
        s += "."
    return s


MEMBER_CLASS = {
    "column": ("IFCCOLUMN", "COLUMN"),
    "wind_column": ("IFCCOLUMN", "COLUMN"),
    "girder": ("IFCBEAM", "BEAM"),
    "beam": ("IFCBEAM", "BEAM"),
    "rafter": ("IFCBEAM", "BEAM"),
    "strut": ("IFCMEMBER", "STRUT"),
    "brace": ("IFCMEMBER", "BRACE"),
    "rod": ("IFCMEMBER", "BRACE"),
    "purlin": ("IFCMEMBER", "PURLIN"),
    "girt": ("IFCMEMBER", "USERDEFINED"),
}
FASTENER_PART = {"anchor": "ANCHORBOLT", "nut": "USERDEFINED", "washer": "USERDEFINED", "turnbuckle": "USERDEFINED"}


def _base_z(p: Part) -> float:
    if p.is_plate or p.start is None or p.end is None:
        return p.centroid().z
    if p.role in ("column", "wind_column"):
        return min(p.start.z, p.end.z)
    return max(p.start.z, p.end.z)


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self._cache: dict[str, int] = {}

    def add(self, entity: str) -> int:
        self.lines.append(entity)
        return len(self.lines)

    def shared(self, entity: str) -> int:
        """Add an entity once (points, directions …) and reuse its id."""
        i = self._cache.get(entity)
        if i is None:
            i = self.add(entity)
            self._cache[entity] = i
        return i

    def point(self, *c: float) -> int:
        return self.shared("IFCCARTESIANPOINT((" + ",".join(_real(round(x, 3)) for x in c) + "))")

    def direction(self, v: Vec3) -> int:
        u = v.unit()
        return self.shared("IFCDIRECTION((" + ",".join(_real(round(x, 6)) for x in (u.x, u.y, u.z)) + "))")

    def axis(self, origin: Vec3, z: Vec3 | None = None, x: Vec3 | None = None) -> int:
        o = self.point(origin.x, origin.y, origin.z)
        if z is None:
            return self.shared(f"IFCAXIS2PLACEMENT3D(#{o},$,$)")
        return self.add(f"IFCAXIS2PLACEMENT3D(#{o},#{self.direction(z)},#{self.direction(x)})")

    def render(self, file_name: str, description: str) -> str:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
        head = [
            "ISO-10303-21;",
            "HEADER;",
            "FILE_DESCRIPTION(('ViewDefinition [ReferenceView_V1.2]'),'2;1');",
            f"FILE_NAME({_str(file_name)},'{now}',(''),(''),'work-automation-agent','work-automation-agent tekla',{_str(description)});",
            "FILE_SCHEMA(('IFC4'));",
            "ENDSEC;",
            "DATA;",
        ]
        body = [f"#{i}={e};" for i, e in enumerate(self.lines, start=1)]
        return "\n".join(head + body + ["ENDSEC;", "END-ISO-10303-21;", ""])


def _ccw(poly: list[tuple[float, float]]) -> list[tuple[float, float]]:
    a = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        a += x0 * y1 - x1 * y0
    return list(poly) if a >= 0 else list(reversed(poly))


class IfcExporter:
    def __init__(self, model: SteelModel, project_name: str = "", description: str = "") -> None:
        self.m = model
        self.w = _Writer()
        self.project_name = project_name or model.name
        self.description = description
        self._bolt_maps: dict[tuple[int, float], int] = {}

    # ------------------------------------------------------------ geometry
    def _prism_solid(self, frame, poly, z0: float, z1: float) -> int | None:
        w = self.w
        if z1 - z0 < 1e-3 or len(poly) < 3:
            return None
        pts = _ccw(poly)
        ids = [w.point(round(u, 2), round(v, 2)) for u, v in pts]
        curve = w.add("IFCPOLYLINE((" + ",".join(f"#{i}" for i in ids + [ids[0]]) + "))")
        area = w.add(f"IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#{curve})")
        n = frame.ex.cross(frame.ey).unit()
        if n.dot(frame.ez) >= 0:
            org = frame.origin + frame.ez * z0
        else:  # left-handed frame: extrude from the far face back along +n
            org = frame.origin + frame.ez * z1
        pos = w.axis(org, n, frame.ex)
        up = w.direction(Vec3(0, 0, 1))
        return w.add(f"IFCEXTRUDEDAREASOLID(#{area},#{pos},#{up},{_real(round(z1 - z0, 3))})")

    def _shape(self, items: list[int], kind: str = "SweptSolid") -> int | None:
        if not items:
            return None
        rep = self.w.add(f"IFCSHAPEREPRESENTATION(#{self.body},'Body','{kind}',(" + ",".join(f"#{i}" for i in items) + "))")
        return self.w.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{rep}))")

    def _part_shape(self, part: Part) -> int | None:
        items = [s for pr in part.prisms() if (s := self._prism_solid(pr.frame, pr.poly, pr.z0, pr.z1))]
        return self._shape(items)

    def _hexagon(self, af: float) -> list[tuple[float, float]]:
        r = af / math.sqrt(3)
        return [(r * math.cos(math.pi / 3 * k), r * math.sin(math.pi / 3 * k)) for k in range(6)]

    def _circle(self, d: float, n: int = 16) -> list[tuple[float, float]]:
        return [(d / 2 * math.cos(2 * math.pi * k / n), d / 2 * math.sin(2 * math.pi * k / n)) for k in range(n)]

    def _bolt_map(self, diameter: int, grip: float) -> int:
        key = (diameter, round(grip, 1))
        if key in self._bolt_maps:
            return self._bolt_maps[key]
        from agent.tekla.geometry import Frame

        spec = BOLTS[diameter]
        g = grip / 2
        f = Frame(Vec3(0, 0, 0), Vec3(1, 0, 0), Vec3(0, 1, 0), Vec3(0, 0, 1))
        wt = spec.washer_t
        length = spec.length_for(grip)
        items = [
            self._prism_solid(f, self._hexagon(spec.across_flats), -g - wt - spec.head_k, -g - wt),  # head
            self._prism_solid(f, self._circle(spec.washer_d), -g - wt, -g),  # washer
            self._prism_solid(f, self._circle(diameter, 12), -g - wt, -g - wt + length),  # shank
            self._prism_solid(f, self._circle(spec.washer_d), g, g + wt),  # washer
            self._prism_solid(f, self._hexagon(spec.across_flats), g + wt, g + wt + spec.nut_m),  # nut
        ]
        rep = self.w.add(f"IFCSHAPEREPRESENTATION(#{self.body},'Body','SweptSolid',(" + ",".join(f"#{i}" for i in items if i) + "))")
        origin = self.w.axis(Vec3(0, 0, 0))
        rmap = self.w.add(f"IFCREPRESENTATIONMAP(#{origin},#{rep})")
        self._bolt_maps[key] = rmap
        return rmap

    def _bolt_shape(self, g: BoltGroup) -> int | None:
        rmap = self._bolt_map(g.diameter, g.grip)
        w = self.w
        a1, a2, a3 = w.direction(g.xdir), w.direction(g.ydir), w.direction(g.normal)
        items = []
        for p in g.positions():
            op = w.add(f"IFCCARTESIANTRANSFORMATIONOPERATOR3D(#{a1},#{a2},#{w.point(p.x, p.y, p.z)},1.,#{a3})")
            items.append(w.add(f"IFCMAPPEDITEM(#{rmap},#{op})"))
        return self._shape(items, "MappedRepresentation")

    # ------------------------------------------------------------ semantics
    def _pset(self, name: str, owner: int, values: list[tuple[str, str]]) -> None:
        w = self.w
        props = [w.add(f"IFCPROPERTYSINGLEVALUE({_str(k)},$,{v},$)") for k, v in values]
        ps = w.add(f"IFCPROPERTYSET('{ifc_guid(f'pset:{name}:{owner}')}',$,{_str(name)},$,(" + ",".join(f"#{i}" for i in props) + "))")
        w.add(f"IFCRELDEFINESBYPROPERTIES('{ifc_guid(f'rdp:{name}:{owner}')}',$,$,$,(#{owner}),#{ps})")

    @staticmethod
    def _label(s: str) -> str:
        return f"IFCLABEL({_str(s)})"

    def _storey_for(self, z: float) -> int:
        best = self.storeys[0][1]
        for elev, sid in self.storeys:
            if z >= elev - 50:
                best = sid
        return best

    def build(self, file_name: str = "model.ifc") -> str:
        m, w = self.m, self.w
        origin = w.axis(Vec3(0, 0, 0))
        ctx = w.add(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#{origin},$)")
        self.body = w.add(f"IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Body','Model',*,*,*,*,#{ctx},$,.MODEL_VIEW.,$)")
        axis_ctx = w.add(f"IFCGEOMETRICREPRESENTATIONSUBCONTEXT('Axis','Model',*,*,*,*,#{ctx},$,.GRAPH_VIEW.,$)")
        u_len = w.add("IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.)")
        u_ang = w.add("IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.)")
        u_mass = w.add("IFCSIUNIT(*,.MASSUNIT.,.KILO.,.GRAM.)")
        u_area = w.add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
        units = w.add(f"IFCUNITASSIGNMENT((#{u_len},#{u_ang},#{u_mass},#{u_area}))")
        project = w.add(f"IFCPROJECT('{ifc_guid('project:' + m.name)}',$,{_str(self.project_name)},{_str(self.description)},$,$,$,(#{ctx}),#{units})")
        site_plc = w.add(f"IFCLOCALPLACEMENT($,#{origin})")
        site = w.add(f"IFCSITE('{ifc_guid('site')}',$,'Site',$,$,#{site_plc},$,$,.ELEMENT.,$,$,$,$,$)")
        bld_plc = w.add(f"IFCLOCALPLACEMENT(#{site_plc},#{origin})")
        building = w.add(f"IFCBUILDING('{ifc_guid('building')}',$,{_str(self.project_name)},$,$,#{bld_plc},$,$,.ELEMENT.,$,$,$)")
        w.add(f"IFCRELAGGREGATES('{ifc_guid('agg:project')}',$,$,$,#{project},(#{site}))")
        w.add(f"IFCRELAGGREGATES('{ifc_guid('agg:site')}',$,$,$,#{site},(#{building}))")
        levels = m.levels or [("GL", 0.0)]
        self.storeys: list[tuple[float, int]] = []
        storey_plc: dict[int, int] = {}
        for name, z in sorted(levels, key=lambda t: t[1]):
            plc = w.add(f"IFCLOCALPLACEMENT(#{bld_plc},#{origin})")
            sid = w.add(f"IFCBUILDINGSTOREY('{ifc_guid('storey:' + name)}',$,{_str(name)},$,$,#{plc},$,$,.ELEMENT.,{_real(z)})")
            self.storeys.append((z, sid))
            storey_plc[sid] = plc
        w.add(f"IFCRELAGGREGATES('{ifc_guid('agg:building')}',$,$,$,#{building},(" + ",".join(f"#{s}" for _, s in self.storeys) + "))")
        contained: dict[int, list[int]] = {sid: [] for _, sid in self.storeys}
        first = self.storeys[0][1]

        # grid
        if m.grid_x and m.grid_y:
            xs = [x for _, x in m.grid_x]
            ys = [y for _, y in m.grid_y]
            ext = 2000.0

            curves: list[int] = []

            def gaxis(tag: str, a: tuple[float, float], b: tuple[float, float]) -> int:
                c = w.add(f"IFCPOLYLINE((#{w.point(*a)},#{w.point(*b)}))")
                curves.append(c)
                return w.add(f"IFCGRIDAXIS({_str(tag)},#{c},.T.)")

            u_axes = [gaxis(n, (x, min(ys) - ext), (x, max(ys) + ext)) for n, x in m.grid_x]
            v_axes = [gaxis(n, (min(xs) - ext, y), (max(xs) + ext, y)) for n, y in m.grid_y]
            gset = w.add("IFCGEOMETRICCURVESET((" + ",".join(f"#{c}" for c in curves) + "))")
            grep = w.add(f"IFCSHAPEREPRESENTATION(#{axis_ctx},'FootPrint','GeometricCurveSet',(#{gset}))")
            gshape = w.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{grep}))")
            gplc = w.add(f"IFCLOCALPLACEMENT(#{storey_plc[first]},#{origin})")
            grid = w.add(f"IFCGRID('{ifc_guid('grid')}',$,'Grid',$,$,#{gplc},#{gshape},(" + ",".join(f"#{a}" for a in u_axes)
                         + "),(" + ",".join(f"#{a}" for a in v_axes) + "),$,.RECTANGULAR.)")
            contained[first].append(grid)

        # parts
        conn_desc = {c.uid: c.description for c in m.connections}
        part_ids: dict[str, int] = {}
        by_material: dict[str, list[int]] = {}
        for uid, p in m.parts.items():
            plc = w.add(f"IFCLOCALPLACEMENT(#{storey_plc[first]},#{origin})")
            shape = self._part_shape(p)
            sref = f"#{shape}" if shape else "$"
            guid = ifc_guid("part:" + uid)
            name = _str(p.name)
            desc = _str(p.description())
            tag = _str(p.mark or uid)
            if p.is_plate:
                if p.role in FASTENER_PART:
                    eid = w.add(f"IFCMECHANICALFASTENER('{guid}',$,{name},{desc},{_str(p.role.upper())},#{plc},{sref},{tag},$,$,.USERDEFINED.)")
                else:
                    eid = w.add(f"IFCPLATE('{guid}',$,{name},{desc},{_str(p.role.upper())},#{plc},{sref},{tag},.USERDEFINED.)")
            elif p.role in FASTENER_PART:
                assert p.profile is not None
                pd = FASTENER_PART[p.role]
                eid = w.add(f"IFCMECHANICALFASTENER('{guid}',$,{name},{desc},{_str(p.role.upper())},#{plc},{sref},{tag},"
                            f"{_real(p.profile.h)},{_real(round(p.length, 1))},.{pd}.)")
            else:
                ent, pd = MEMBER_CLASS.get(p.role, ("IFCMEMBER", "MEMBER"))
                otype = _str(p.role.upper()) if pd == "USERDEFINED" else "$"
                eid = w.add(f"{ent}('{guid}',$,{name},{desc},{otype},#{plc},{sref},{tag},.{pd}.)")
            part_ids[uid] = eid
            by_material.setdefault(p.material, []).append(eid)
            props = [
                ("Mark", self._label(p.mark)),
                ("AssemblyMark", self._label(p.assembly_mark)),
                ("Profile", self._label(p.description())),
                ("Material", self._label(p.material)),
                ("Class", self._label(p.tekla_class)),
                ("Length", f"IFCLENGTHMEASURE({_real(round(p.length, 1))})"),
                ("Weight", f"IFCMASSMEASURE({_real(round(p.weight, 2))})"),
                ("PaintArea", f"IFCAREAMEASURE({_real(round(p.area_m2, 3))})"),
            ]
            if p.connection:
                props.append(("Connection", self._label(conn_desc.get(p.connection, p.connection))))
            if p.grid:
                props.append(("Grid", self._label(p.grid)))
            if p.level:
                props.append(("Level", self._label(p.level)))
            self._pset("SteelDetailing_Part", eid, props)
        for mat, ids in by_material.items():
            mid = w.add(f"IFCMATERIAL({_str(mat)},$,'Steel')")
            w.add(f"IFCRELASSOCIATESMATERIAL('{ifc_guid('mat:' + mat)}',$,$,$,(" + ",".join(f"#{i}" for i in ids) + f"),#{mid})")

        # assemblies
        for asm, members in m.assemblies().items():
            main = m.parts[asm]
            plc = w.add(f"IFCLOCALPLACEMENT(#{storey_plc[first]},#{origin})")
            aid = w.add(f"IFCELEMENTASSEMBLY('{ifc_guid('asm:' + asm)}',$,{_str(main.name)},$,{_str(main.assembly_mark)},#{plc},$,"
                        f"{_str(main.assembly_mark)},.FACTORY.,.USERDEFINED.)")
            w.add(f"IFCRELAGGREGATES('{ifc_guid('aggasm:' + asm)}',$,$,$,#{aid},(" + ",".join(f"#{part_ids[u]}" for u in members) + "))")
            weight = sum(m.parts[u].weight for u in members)
            self._pset("SteelDetailing_Assembly", aid, [
                ("AssemblyMark", self._label(main.assembly_mark)),
                ("MainPart", self._label(main.mark)),
                ("PartCount", f"IFCCOUNTMEASURE({len(members)})"),
                ("Weight", f"IFCMASSMEASURE({_real(round(weight, 2))})"),
            ])
            contained[self._storey_for(_base_z(main))].append(aid)

        # bolts
        for g in m.bolts:
            if g.kind != "bolt":
                continue
            plc = w.add(f"IFCLOCALPLACEMENT(#{storey_plc[first]},#{origin})")
            shape = self._bolt_shape(g)
            desc = f"{g.count} x M{g.diameter}x{g.length:.0f} {g.grade} ({'현장' if g.site else '공장'})"
            bid = w.add(f"IFCMECHANICALFASTENER('{ifc_guid('bolt:' + g.uid)}',$,{_str('BOLT M' + str(g.diameter))},{_str(desc)},$,"
                        f"#{plc},#{shape},{_str(g.uid)},{_real(g.diameter)},{_real(g.length)},.BOLT.)")
            self._pset("SteelDetailing_Bolt", bid, [
                ("Standard", self._label(g.grade)),
                ("Size", f"IFCLENGTHMEASURE({_real(g.diameter)})"),
                ("Length", f"IFCLENGTHMEASURE({_real(g.length)})"),
                ("Count", f"IFCCOUNTMEASURE({g.count})"),
                ("Grip", f"IFCLENGTHMEASURE({_real(round(g.grip, 1))})"),
                ("HoleDiameter", f"IFCLENGTHMEASURE({_real(g.diameter + g.hole_tolerance)})"),
                ("Site", f"IFCBOOLEAN({'.T.' if g.site else '.F.'})"),
                ("Connection", self._label(conn_desc.get(g.connection, g.connection))),
            ])
            contained[self._storey_for(g.origin.z)].append(bid)
            parts = [part_ids[u] for u in g.parts if u in part_ids]
            if len(parts) >= 2:
                w.add(f"IFCRELCONNECTSWITHREALIZINGELEMENTS('{ifc_guid('rcb:' + g.uid)}',$,$,$,$,#{parts[0]},#{parts[1]},(#{bid}),'BOLTED')")

        # welds
        for wd in m.welds:
            if wd.main not in part_ids or wd.secondary not in part_ids:
                continue
            plc = w.add(f"IFCLOCALPLACEMENT(#{storey_plc[first]},#{origin})")
            label = f"{'CJP' if wd.kind == 'cjp' else f'FILLET {wd.size:g}'} L={wd.length:.0f} {'SHOP' if wd.shop else 'SITE'}"
            fid = w.add(f"IFCFASTENER('{ifc_guid('weld:' + wd.uid)}',$,{_str('WELD')},{_str(label)},$,#{plc},$,{_str(wd.uid)},.WELD.)")
            self._pset("SteelDetailing_Weld", fid, [
                ("Type", self._label(wd.kind)),
                ("Size", f"IFCLENGTHMEASURE({_real(wd.size)})"),
                ("Length", f"IFCLENGTHMEASURE({_real(round(wd.length, 1))})"),
                ("BothSides", f"IFCBOOLEAN({'.T.' if wd.both_sides else '.F.'})"),
                ("Shop", f"IFCBOOLEAN({'.T.' if wd.shop else '.F.'})"),
            ])
            contained[self._storey_for(m.parts[wd.main].centroid().z)].append(fid)
            w.add(f"IFCRELCONNECTSWITHREALIZINGELEMENTS('{ifc_guid('rcw:' + wd.uid)}',$,$,$,$,#{part_ids[wd.main]},"
                  f"#{part_ids[wd.secondary]},(#{fid}),'WELDED')")

        for sid, items in contained.items():
            if items:
                w.add(f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{ifc_guid(f'cont:{sid}')}',$,$,$,(" + ",".join(f"#{i}" for i in items) + f"),#{sid})")
        return w.render(file_name, self.description or self.project_name)


def export_ifc(model: SteelModel, path: str | Path, project_name: str = "", description: str = "") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = IfcExporter(model, project_name, description).build(path.name)
    path.write_text(text, encoding="ascii")
    return path
