"""Tekla Structures Open API macro (C#) generator.

The generated file is a classic *modeling macro* (copy it to
``<model or XS_MACRO_DIRECTORY>\\modeling\\`` and run it from Applications & components).
All geometry is embedded as data lines and rebuilt with the Open API:

- grids, profile members (Beam), plates (ContourPlate), fittings, copes (BooleanPart),
- bolt groups (BoltArray, including hole-only anchor groups and slotted holes),
- welds (shop / site) – Tekla forms the assemblies from the shop welds,
- part / assembly prefixes, classes, names and UDAs (USER_FIELD_1 = mark, comment = connection).

Profile orientation is resolved at run time: for every distinct (axis, up) direction a test
HI section is inserted far away, its bounding box is measured in the member's own work plane
and the required RotationOffset is derived – so the result does not depend on the Tekla
version's default orientation rules. Catalog names (profiles, materials, bolt standards)
are looked up in the open model's catalogs with parametric / generic fallbacks.
"""

from __future__ import annotations

from pathlib import Path

from agent.tekla.catalog import BOLT_STANDARD_CANDIDATES, steel
from agent.tekla.geometry import Vec3
from agent.tekla.model import SteelModel


def _f(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _v(p: Vec3, nd: int = 2) -> str:
    if nd == 2:
        return f"{_f(p.x)},{_f(p.y)},{_f(p.z)}"
    return ",".join(f"{c:.6f}".rstrip("0").rstrip(".") or "0" for c in (p.x, p.y, p.z))


def _clean(s: str) -> str:
    return s.replace("|", "/").replace('"', "'").replace("\n", " ").replace("\\", "/")


def material_candidates(name: str) -> list[str]:
    grade = steel(name)
    cands = [name] + list(grade.tekla_candidates)
    out: list[str] = []
    for c in cands + ["SS400", "S275JR", "S235JR"]:
        if c not in out:
            out.append(c)
    return out


def macro_data(model: SteelModel) -> list[str]:
    lines: list[str] = []
    gx = " ".join(_f(x) for _, x in model.grid_x)
    gy = " ".join(_f(y) for _, y in model.grid_y)
    gz = " ".join(_f(z) for _, z in model.levels)
    def labels(items: list[tuple[str, float]]) -> str:
        return " ".join(_clean(n).replace(" ", "_") or "-" for n, _ in items)

    lines.append(f"G|{gx}|{gy}|{gz}|{labels(model.grid_x)}|{labels(model.grid_y)}|{labels(model.levels)}")
    profiles: dict[str, int] = {}
    materials: dict[str, int] = {}
    conn_desc = {c.uid: c.description for c in model.connections}

    def prof_key(p) -> int:
        key = p.name
        if key not in profiles:
            profiles[key] = len(profiles)
            lines.append(f"PR|{profiles[key]}|{','.join(p.tekla_candidates)}|{p.tekla_parametric}|{_f(p.h)}|{_f(p.b)}|{p.kind}")
        return profiles[key]

    def mat_key(name: str) -> int:
        if name not in materials:
            materials[name] = len(materials)
            lines.append(f"MA|{materials[name]}|{','.join(material_candidates(name))}")
        return materials[name]

    index: dict[str, int] = {}
    for uid, p in model.parts.items():
        k = len(index)
        index[uid] = k
        comment = _clean(conn_desc.get(p.connection, ""))[:80]
        common = f"{_clean(p.name)}|{mat_key(p.material)}|{p.tekla_class}|{p.part_prefix}|{p.asm_prefix}|{p.mark}|{p.assembly_mark}|{comment}"
        if p.is_plate:
            assert p.frame is not None and p.poly is not None
            f = p.frame
            pts = ";".join(f"{_f(u)},{_f(v)}" for u, v in p.poly)
            lines.append(f"P|{k}|{common}|{_f(p.thickness)}|{_v(f.origin)}|{_v(f.ex, 6)}|{_v(f.ey, 6)}|{pts}")
        else:
            assert p.profile is not None and p.start is not None and p.end is not None and p.up is not None
            mf = p.mframe
            lines.append(f"M|{k}|{common}|{prof_key(p.profile)}|{_v(p.start)}|{_v(p.end)}|{_v(mf.ey, 6)}")
            for point, normal in p.fittings:
                lines.append(f"F|{k}|{_v(point)}|{_v(normal, 6)}|{_v(mf.ez, 6)}")
            for x0, x1, y0, y1 in p.copes:
                lines.append(f"K|{k}|{_f(x0)}|{_f(x1)}|{_f(y0)}|{_f(y1)}|{_f(p.profile.b + 40)}")
    for g in model.bolts:
        ys = list(g.ys)
        origin = g.origin
        shift = (ys[0] + ys[-1]) / 2
        if abs(shift) > 0.01:
            origin = origin + g.ydir * shift
            ys = [y - shift for y in ys]
        parts = ",".join(str(index[u]) for u in g.parts if u in index)
        lines.append("B|" + "|".join([
            _v(origin), _v(g.xdir, 6), _v(g.normal, 6),
            ",".join(_f(x) for x in g.xs), ",".join(_f(y) for y in ys),
            str(g.diameter), _f(g.grip), "1" if g.site else "0", g.kind, _f(g.hole_tolerance), "1" if g.slotted else "0", parts,
        ]))
    for w in model.welds:
        if w.main in index and w.secondary in index:
            lines.append(f"W|{index[w.main]}|{index[w.secondary]}|{_f(w.size)}|{_f(w.length)}|{'1' if w.shop else '0'}|{w.kind}|"
                         f"{'1' if w.both_sides else '0'}")
    return lines


def render_macro(model: SteelModel, title: str = "") -> str:
    data = macro_data(model)
    chunks = []
    chunk: list[str] = []
    size = 0
    for line in data:
        chunk.append(line)
        size += len(line) + 1
        if size > 60000:
            chunks.append(chunk)
            chunk, size = [], 0
    if chunk:
        chunks.append(chunk)
    parts_cs = ",\n".join('            @"' + "\n".join(c).replace('"', '""') + '"' for c in chunks)
    stats = model.stats()
    header = (f"// {title or model.name}\n// 부재 {stats['members']} · 플레이트 {stats['plates']} · 볼트 {stats['bolts']} · "
              f"용접 {stats['welds']} · 강재량 {stats['weight_t']:.1f} t\n")
    bolt_std = ",".join(f'"{s}"' for s in BOLT_STANDARD_CANDIDATES)
    return (_CS.replace("__HEADER__", header).replace("__DATA__", parts_cs).replace("__BOLTSTD__", bolt_std)
            .replace("__NAME__", _clean(model.name)))


def export_macro(model: SteelModel, path: str | Path, title: str = "") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_macro(model, title), encoding="utf-8-sig")
    return path


def export_console_project(model: SteelModel, folder: str | Path, title: str = "", tekla_version: str = "2024.0.0") -> Path:
    """Same builder as a stand-alone .NET Framework app (Tekla Structures must be running with a model open)."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "TeklaSteelModel.cs").write_text(render_macro(model, title), encoding="utf-8-sig")
    (folder / "Program.cs").write_text(_PROGRAM, encoding="utf-8-sig")
    (folder / "TeklaSteelModel.csproj").write_text(_CSPROJ.replace("__VER__", tekla_version), encoding="utf-8")
    return folder


_PROGRAM = r"""using System;
using Tekla.Structures.Model;

namespace TeklaSteelModelApp
{
    internal static class Program
    {
        [STAThread]
        private static int Main()
        {
            var model = new Model();
            if (!model.GetConnectionStatus())
            {
                Console.WriteLine("Tekla Structures에 연결할 수 없습니다. 모델을 연 상태에서 실행하세요.");
                return 1;
            }
            var report = SteelModelBuilder.Build(model);
            Console.WriteLine(report);
            return 0;
        }
    }
}
"""

_CSPROJ = r"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net48</TargetFramework>
    <PlatformTarget>x64</PlatformTarget>
    <DefineConstants>$(DefineConstants);CONSOLE_APP</DefineConstants>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Tekla.Structures.Model" Version="__VER__" />
    <PackageReference Include="Tekla.Structures.Catalogs" Version="__VER__" />
  </ItemGroup>
</Project>
"""

_CS = r"""// ============================================================================
// Tekla Structures modeling macro — generated by work-automation-agent (tekla)
__HEADER__// 사용법: 이 파일을 모델 폴더 또는 XS_MACRO_DIRECTORY 의 modeling 폴더에 복사 →
//         Tekla [응용 프로그램 및 컴포넌트] > 매크로 에서 실행.  (빈 모델에서 실행 권장)
// 실행 후: 번호 매기기(Numbering)를 실행하면 부재/어셈블리 마크가 확정됩니다.
// ============================================================================
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;
using Tekla.Structures.Catalogs;
using Tekla.Structures.Geometry3d;
using Tekla.Structures.Model;
using Tekla.Structures.Model.Operations;

#if !CONSOLE_APP
namespace Tekla.Technology.Akit.UserScript
{
    public class Script
    {
        public static void Run(Tekla.Technology.Akit.IScript akit)
        {
            Model model = new Model();
            if (!model.GetConnectionStatus()) return;
            string report = SteelModelBuilder.Build(model);
            Operation.DisplayPrompt(report);
        }
    }
}
#endif

public static class SteelModelBuilder
{
    static readonly string[] DATA = new string[] {
__DATA__
    };

    static readonly string[] BOLT_STANDARDS = new string[] { __BOLTSTD__ };
    static readonly CultureInfo IC = CultureInfo.InvariantCulture;

    static Model M;
    static readonly Dictionary<int, string> Profiles = new Dictionary<int, string>();
    static readonly Dictionary<int, double[]> ProfileHB = new Dictionary<int, double[]>();
    static readonly Dictionary<int, string> Materials = new Dictionary<int, string>();
    static readonly Dictionary<int, Part> Parts = new Dictionary<int, Part>();
    static readonly Dictionary<int, Vector[]> Planes = new Dictionary<int, Vector[]>();
    static readonly Dictionary<string, double> RotationCache = new Dictionary<string, double>();
    static HashSet<string> LibProfiles = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    static HashSet<string> LibMaterials = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    static readonly List<KeyValuePair<string, double>> LibBolts = new List<KeyValuePair<string, double>>();
    static int Errors = 0;
    static readonly StringBuilder Log = new StringBuilder();
    static double FarX = 1.0e7;

    public static string Build(Model model)
    {
        M = model;
        WorkPlaneHandler wph = M.GetWorkPlaneHandler();
        TransformationPlane original = wph.GetCurrentTransformationPlane();
        wph.SetCurrentTransformationPlane(new TransformationPlane());
        LoadCatalogs();
        int nMembers = 0, nPlates = 0, nBolts = 0, nWelds = 0, nCuts = 0;
        int line = 0;
        try
        {
            foreach (string chunk in DATA)
            {
                foreach (string raw in chunk.Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries))
                {
                    line++;
                    if (line % 250 == 0) Operation.DisplayPrompt("철골 모델 생성 중... " + line + " 행");
                    string[] f = raw.Trim().Split('|');
                    try
                    {
                        switch (f[0])
                        {
                            case "G": Grid(f); break;
                            case "PR": Profile(f); break;
                            case "MA": Material(f); break;
                            case "M": if (Member(f)) nMembers++; break;
                            case "F": Fit(f); break;
                            case "K": if (Cope(f)) nCuts++; break;
                            case "P": if (Plate(f)) nPlates++; break;
                            case "B": nBolts += BoltGroupFrom(f); break;
                            case "W": if (WeldFrom(f)) nWelds++; break;
                        }
                    }
                    catch (Exception ex)
                    {
                        Errors++;
                        if (Errors < 30) Log.AppendLine(f[0] + " #" + (f.Length > 1 ? f[1] : "") + ": " + ex.Message);
                    }
                }
            }
        }
        finally
        {
            wph.SetCurrentTransformationPlane(original);
            M.CommitChanges();
        }
        string report = string.Format(IC, "__NAME__: 부재 {0}, 플레이트 {1}, 볼트 {2}, 용접 {3}, 따내기 {4}, 오류 {5}",
            nMembers, nPlates, nBolts, nWelds, nCuts, Errors);
        if (Errors > 0) report += Environment.NewLine + Log.ToString();
        return report;
    }

    // ------------------------------------------------------------------ helpers
    static double D(string s) { return double.Parse(s, NumberStyles.Float, IC); }
    static Point P(string s) { string[] a = s.Split(','); return new Point(D(a[0]), D(a[1]), D(a[2])); }
    static Vector V(string s) { string[] a = s.Split(','); return new Vector(D(a[0]), D(a[1]), D(a[2])); }
    static double[] L(string s)
    {
        if (string.IsNullOrEmpty(s)) return new double[0];
        string[] a = s.Split(',');
        double[] r = new double[a.Length];
        for (int i = 0; i < a.Length; i++) r[i] = D(a[i]);
        return r;
    }
    static Vector Unit(Vector v) { double l = Math.Sqrt(v.X * v.X + v.Y * v.Y + v.Z * v.Z); return new Vector(v.X / l, v.Y / l, v.Z / l); }
    static Vector Cross(Vector a, Vector b) { return new Vector(a.Y * b.Z - a.Z * b.Y, a.Z * b.X - a.X * b.Z, a.X * b.Y - a.Y * b.X); }
    static double Dot(Vector a, Vector b) { return a.X * b.X + a.Y * b.Y + a.Z * b.Z; }
    static Point Add(Point p, Vector v, double k) { return new Point(p.X + v.X * k, p.Y + v.Y * k, p.Z + v.Z * k); }

    static void SetPlane(Point origin, Vector x, Vector y)
    {
        M.GetWorkPlaneHandler().SetCurrentTransformationPlane(new TransformationPlane(origin, x, y));
    }
    static void GlobalPlane() { M.GetWorkPlaneHandler().SetCurrentTransformationPlane(new TransformationPlane()); }

    static void LoadCatalogs()
    {
        try
        {
            CatalogHandler ch = new CatalogHandler();
            if (!ch.GetConnectionStatus()) return;
            LibraryProfileItemEnumerator pe = ch.GetLibraryProfileItems();
            while (pe.MoveNext()) LibProfiles.Add(pe.Current.ProfileName);
            MaterialItemEnumerator me = ch.GetMaterialItems();
            while (me.MoveNext()) LibMaterials.Add(me.Current.MaterialName);
            BoltItemEnumerator be = ch.GetBoltItems();
            while (be.MoveNext()) LibBolts.Add(new KeyValuePair<string, double>(be.Current.Standard, be.Current.Size));
        }
        catch (Exception ex) { Log.AppendLine("카탈로그 조회 실패: " + ex.Message); }
    }

    static string BoltStandard(double size)
    {
        foreach (string s in BOLT_STANDARDS)
            foreach (KeyValuePair<string, double> kv in LibBolts)
                if (string.Equals(kv.Key, s, StringComparison.OrdinalIgnoreCase) && Math.Abs(kv.Value - size) < 0.1) return kv.Key;
        foreach (KeyValuePair<string, double> kv in LibBolts)
            if (Math.Abs(kv.Value - size) < 0.1) return kv.Key;
        return BOLT_STANDARDS[0];
    }

    // ------------------------------------------------------------------ records
    static void Grid(string[] f)
    {
        Tekla.Structures.Model.Grid g = new Tekla.Structures.Model.Grid();
        g.Origin = new Point(0, 0, 0);
        g.CoordinateX = Spacing(f[1]);
        g.CoordinateY = Spacing(f[2]);
        g.CoordinateZ = Spacing(f[3]);
        g.LabelX = f[4];
        g.LabelY = f[5];
        g.LabelZ = f[6];
        g.ExtensionLeftX = 2000; g.ExtensionRightX = 2000; g.ExtensionLeftY = 2000; g.ExtensionRightY = 2000;
        g.Insert();
    }

    static string Spacing(string absolute)
    {
        // Tekla grid coordinates: first absolute value followed by spacings
        string[] a = absolute.Split(' ');
        StringBuilder sb = new StringBuilder(a[0]);
        for (int i = 1; i < a.Length; i++) sb.Append(' ').Append((D(a[i]) - D(a[i - 1])).ToString("0.##", IC));
        return sb.ToString();
    }

    static void Profile(string[] f)
    {
        int key = int.Parse(f[1], IC);
        string chosen = f[3];
        foreach (string c in f[2].Split(','))
            if (LibProfiles.Contains(c)) { chosen = c; break; }
        Profiles[key] = chosen;
        ProfileHB[key] = new double[] { D(f[4]), D(f[5]), f[6] == "H" ? 1 : 0 };
    }

    static void Material(string[] f)
    {
        int key = int.Parse(f[1], IC);
        string[] c = f[2].Split(',');
        string chosen = c[0];
        if (LibMaterials.Count > 0)
            foreach (string s in c)
                if (LibMaterials.Contains(s)) { chosen = s; break; }
        Materials[key] = chosen;
    }

    static void Common(Part part, string[] f)
    {
        // f: tag|idx|name|mat|class|partPrefix|asmPrefix|mark|asmMark|comment
        part.Name = f[2];
        part.Material.MaterialString = Materials[int.Parse(f[3], IC)];
        part.Class = f[4];
        part.Finish = "PAINT";
        part.PartNumber.Prefix = f[5];
        part.PartNumber.StartNumber = 1;
        part.AssemblyNumber.Prefix = f[6];
        part.AssemblyNumber.StartNumber = 1;
    }

    static void Uda(Part part, string[] f)
    {
        try
        {
            part.SetUserProperty("USER_FIELD_1", f[7]);
            part.SetUserProperty("USER_FIELD_2", f[8]);
            if (f[9].Length > 0) part.SetUserProperty("comment", f[9]);
        }
        catch { }
    }

    static bool Member(string[] f)
    {
        int idx = int.Parse(f[1], IC);
        int pk = int.Parse(f[10], IC);
        Point s = P(f[11]), e = P(f[12]);
        Vector up = V(f[13]);
        Vector x = Unit(new Vector(e.X - s.X, e.Y - s.Y, e.Z - s.Z));
        double len = Math.Sqrt(Math.Pow(e.X - s.X, 2) + Math.Pow(e.Y - s.Y, 2) + Math.Pow(e.Z - s.Z, 2));
        Vector z = Unit(up);
        Vector y = Unit(Cross(z, x));
        double rot = RotationFor(pk, x, y);
        SetPlane(s, x, y);
        Beam b = new Beam(new Point(0, 0, 0), new Point(len, 0, 0));
        b.Profile.ProfileString = Profiles[pk];
        Common(b, f);
        b.Position.Plane = Position.PlaneEnum.MIDDLE;
        b.Position.Depth = Position.DepthEnum.MIDDLE;
        b.Position.Rotation = Position.RotationEnum.FRONT;
        b.Position.RotationOffset = rot;
        bool ok = b.Insert();
        GlobalPlane();
        if (!ok) { Errors++; return false; }
        Uda(b, f);
        Parts[idx] = b;
        Planes[idx] = new Vector[] { new Vector(s.X, s.Y, s.Z), x, z };
        return true;
    }

    // Rotation offset (degrees) so that the profile height follows the local z of the plane (x, y).
    static double RotationFor(int pk, Vector x, Vector y)
    {
        double[] hb = ProfileHB[pk];
        if (hb[2] < 0.5) return 0.0; // round bars
        string key = string.Format(IC, "{0:0.000},{1:0.000},{2:0.000}|{3:0.000},{4:0.000},{5:0.000}", x.X, x.Y, x.Z, y.X, y.Y, y.Z);
        double cached;
        if (RotationCache.TryGetValue(key, out cached)) return cached;
        double result = 0.0;
        const double H = 300.0, Bw = 100.0;
        Point far = new Point(FarX, FarX, 0);
        FarX += 5000;
        try
        {
            SetPlane(far, x, y);
            Beam t = new Beam(new Point(0, 0, 0), new Point(1000, 0, 0));
            t.Profile.ProfileString = "HI300-10-10*100";
            t.Material.MaterialString = Materials.Count > 0 ? Materials[0] : "SS400";
            t.Position.Plane = Position.PlaneEnum.MIDDLE;
            t.Position.Depth = Position.DepthEnum.MIDDLE;
            t.Position.Rotation = Position.RotationEnum.FRONT;
            t.Position.RotationOffset = 0.0;
            if (t.Insert())
            {
                double dz, dy;
                Measure(t, out dy, out dz);
                if (!(Math.Abs(dz - H) < 2.0 && Math.Abs(dy - Bw) < 2.0))
                {
                    double c = (dz * H - dy * Bw) / (H * H - Bw * Bw);
                    double sn = (dy * H - dz * Bw) / (H * H - Bw * Bw);
                    double phi = Math.Atan2(sn, c) * 180.0 / Math.PI;
                    foreach (double trial in new double[] { phi, -phi, 90.0, -90.0 })
                    {
                        t.Position.RotationOffset = trial;
                        t.Modify();
                        Measure(t, out dy, out dz);
                        if (Math.Abs(dz - H) < 2.0 && Math.Abs(dy - Bw) < 2.0) { result = trial; break; }
                    }
                }
                t.Delete();
            }
        }
        catch (Exception ex) { Log.AppendLine("방향 보정 실패: " + ex.Message); }
        GlobalPlane();
        RotationCache[key] = result;
        return result;
    }

    static void Measure(Part p, out double dy, out double dz)
    {
        Solid sol = p.GetSolid();
        dy = sol.MaximumPoint.Y - sol.MinimumPoint.Y;
        dz = sol.MaximumPoint.Z - sol.MinimumPoint.Z;
    }

    static void Fit(string[] f)
    {
        Part part;
        if (!Parts.TryGetValue(int.Parse(f[1], IC), out part)) return;
        Point o = P(f[2]);
        Vector n = Unit(V(f[3]));
        Vector a1 = Unit(V(f[4]));
        Vector a2 = Unit(Cross(n, a1));
        GlobalPlane();
        Fitting fit = new Fitting();
        fit.Plane = new Plane();
        fit.Plane.Origin = o;
        fit.Plane.AxisX = a1;
        fit.Plane.AxisY = a2;
        fit.Father = part;
        fit.Insert();
    }

    static bool Cope(string[] f)
    {
        int idx = int.Parse(f[1], IC);
        Part part;
        Vector[] pl;
        if (!Parts.TryGetValue(idx, out part) || !Planes.TryGetValue(idx, out pl)) return false;
        double x0 = D(f[2]), x1 = D(f[3]), y0 = D(f[4]), y1 = D(f[5]), w = D(f[6]);
        // cut body in the member's (axis, depth) plane, thickness across the flange width
        Point s = new Point(pl[0].X, pl[0].Y, pl[0].Z);
        SetPlane(s, pl[1], pl[2]);
        ContourPlate cut = new ContourPlate();
        cut.AddContourPoint(new ContourPoint(new Point(x0, y0, 0), null));
        cut.AddContourPoint(new ContourPoint(new Point(x1, y0, 0), null));
        cut.AddContourPoint(new ContourPoint(new Point(x1, y1, 0), null));
        cut.AddContourPoint(new ContourPoint(new Point(x0, y1, 0), null));
        cut.Profile.ProfileString = "PL" + w.ToString("0", IC);
        cut.Material.MaterialString = Materials.Count > 0 ? Materials[0] : "SS400";
        cut.Class = BooleanPart.BooleanOperativeClassName;
        cut.Position.Depth = Position.DepthEnum.MIDDLE;
        bool ok = false;
        if (cut.Insert())
        {
            BooleanPart bp = new BooleanPart();
            bp.Father = part;
            bp.SetOperativePart(cut);
            bp.Type = BooleanPart.BooleanTypeEnum.BOOLEAN_CUT;
            ok = bp.Insert();
            cut.Delete();
        }
        GlobalPlane();
        return ok;
    }

    static bool Plate(string[] f)
    {
        int idx = int.Parse(f[1], IC);
        double t = D(f[10]);
        Point o = P(f[11]);
        Vector ex = Unit(V(f[12])), ey = Unit(V(f[13]));
        SetPlane(o, ex, ey);
        ContourPlate cp = new ContourPlate();
        foreach (string pt in f[14].Split(';'))
        {
            string[] uv = pt.Split(',');
            cp.AddContourPoint(new ContourPoint(new Point(D(uv[0]), D(uv[1]), 0), null));
        }
        cp.Profile.ProfileString = "PL" + t.ToString("0.#", IC);
        Common(cp, f);
        cp.Position.Depth = Position.DepthEnum.MIDDLE;
        bool ok = cp.Insert();
        GlobalPlane();
        if (!ok) { Errors++; return false; }
        Uda(cp, f);
        Parts[idx] = cp;
        return true;
    }

    static int BoltGroupFrom(string[] f)
    {
        // B|origin|xdir|normal|xs|ys|d|grip|site|kind|tol|slotted|parts
        Point o = P(f[1]);
        Vector xd = Unit(V(f[2])), n = Unit(V(f[3]));
        Vector yd = Unit(Cross(n, xd));
        double[] xs = L(f[4]), ys = L(f[5]);
        double d = D(f[6]), grip = D(f[7]);
        bool site = f[8] == "1", holeOnly = f[9] == "anchor", slotted = f[11] == "1";
        List<Part> ps = new List<Part>();
        foreach (string s in f[12].Split(','))
        {
            Part p;
            if (s.Length > 0 && Parts.TryGetValue(int.Parse(s, IC), out p)) ps.Add(p);
        }
        if (ps.Count < 1) return 0;
        SetPlane(o, xd, yd);
        BoltArray ba = new BoltArray();
        ba.PartToBeBolted = ps[0];
        ba.PartToBoltTo = ps.Count > 1 ? ps[1] : ps[0];
        for (int i = 2; i < ps.Count; i++) ba.AddOtherPartToBolt(ps[i]);
        ba.FirstPosition = new Point(xs[0], 0, 0);
        ba.SecondPosition = new Point(xs[0] + Math.Max(100.0, xs[xs.Length - 1] - xs[0] + 100.0), 0, 0);
        if (xs.Length == 1) ba.AddBoltDistX(0);
        for (int i = 1; i < xs.Length; i++) ba.AddBoltDistX(xs[i] - xs[i - 1]);
        if (ys.Length == 1) ba.AddBoltDistY(0);
        for (int i = 1; i < ys.Length; i++) ba.AddBoltDistY(ys[i] - ys[i - 1]);
        ba.BoltSize = d;
        ba.BoltStandard = BoltStandard(d);
        ba.BoltType = site ? BoltGroup.BoltTypeEnum.BOLT_TYPE_SITE : BoltGroup.BoltTypeEnum.BOLT_TYPE_WORKSHOP;
        ba.CutLength = 2.0 * grip + 40.0;
        ba.ExtraLength = 0.0;
        ba.Tolerance = D(f[10]);
        ba.ThreadInMaterial = BoltGroup.BoltThreadInMaterialEnum.THREAD_IN_MATERIAL_NO;
        ba.Position.Rotation = BoltRotation();
        ba.Position.Plane = Position.PlaneEnum.MIDDLE;
        ba.Position.Depth = Position.DepthEnum.MIDDLE;
        if (holeOnly)
        {
            ba.Bolt = false;
            ba.Washer1 = false; ba.Washer2 = false; ba.Washer3 = false; ba.Nut1 = false; ba.Nut2 = false;
        }
        if (slotted)
        {
            ba.HoleType = BoltGroup.BoltHoleTypeEnum.HOLE_TYPE_SLOTTED;
            ba.SlottedHoleX = 30.0;
            ba.SlottedHoleY = 0.0;
            ba.Hole1 = true; ba.Hole2 = true;
        }
        bool ok = ba.Insert();
        GlobalPlane();
        if (!ok) { Errors++; return 0; }
        return holeOnly ? 0 : xs.Length * ys.Length;
    }

    // Which bolt-group rotation puts the Y bolt lines in the work plane (bolt axis = work plane z):
    // measured once with a test plate far from the model.
    static bool BoltRotKnown = false;
    static Position.RotationEnum BoltRot = Position.RotationEnum.FRONT;
    static Position.RotationEnum BoltRotation()
    {
        if (BoltRotKnown) return BoltRot;
        BoltRotKnown = true;
        WorkPlaneHandler wph = M.GetWorkPlaneHandler();
        TransformationPlane keep = wph.GetCurrentTransformationPlane();
        try
        {
            SetPlane(new Point(-FarX, -FarX, 0), new Vector(1, 0, 0), new Vector(0, 1, 0));
            ContourPlate t = new ContourPlate();
            t.AddContourPoint(new ContourPoint(new Point(-200, -200, 0), null));
            t.AddContourPoint(new ContourPoint(new Point(200, -200, 0), null));
            t.AddContourPoint(new ContourPoint(new Point(200, 200, 0), null));
            t.AddContourPoint(new ContourPoint(new Point(-200, 200, 0), null));
            t.Profile.ProfileString = "PL20";
            t.Material.MaterialString = Materials.Count > 0 ? Materials[0] : "SS400";
            t.Position.Depth = Position.DepthEnum.MIDDLE;
            if (t.Insert())
            {
                foreach (Position.RotationEnum r in new Position.RotationEnum[] {
                    Position.RotationEnum.FRONT, Position.RotationEnum.TOP, Position.RotationEnum.BACK, Position.RotationEnum.BELOW })
                {
                    BoltArray b = new BoltArray();
                    b.PartToBeBolted = t; b.PartToBoltTo = t;
                    b.FirstPosition = new Point(0, 0, 0);
                    b.SecondPosition = new Point(100, 0, 0);
                    b.AddBoltDistX(0); b.AddBoltDistY(100);
                    b.BoltSize = 20; b.BoltStandard = BoltStandard(20); b.CutLength = 60;
                    b.Position.Rotation = r;
                    b.Position.Plane = Position.PlaneEnum.MIDDLE;
                    b.Position.Depth = Position.DepthEnum.MIDDLE;
                    if (!b.Insert()) continue;
                    b.Select();
                    bool good = b.BoltPositions.Count == 2;
                    foreach (object o in b.BoltPositions)
                    {
                        Point q = o as Point;
                        if (q == null || Math.Abs(q.Z) > 1.0 || Math.Abs(Math.Abs(q.Y) - 50.0) > 1.0) good = false;
                    }
                    b.Delete();
                    if (good) { BoltRot = r; break; }
                }
                t.Delete();
            }
        }
        catch (Exception ex) { Log.AppendLine("볼트 방향 보정 실패: " + ex.Message); }
        wph.SetCurrentTransformationPlane(keep);
        return BoltRot;
    }

    static bool WeldFrom(string[] f)
    {
        Part a, b;
        if (!Parts.TryGetValue(int.Parse(f[1], IC), out a) || !Parts.TryGetValue(int.Parse(f[2], IC), out b)) return false;
        GlobalPlane();
        Weld w = new Weld();
        w.MainObject = a;
        w.SecondaryObject = b;
        double size = D(f[3]);
        BaseWeld.WeldTypeEnum type = BaseWeld.WeldTypeEnum.WELD_TYPE_FILLET;
        if (f[6] == "cjp")
        {
            try { type = (BaseWeld.WeldTypeEnum)Enum.Parse(typeof(BaseWeld.WeldTypeEnum), "WELD_TYPE_BEVEL_GROOVE_SINGLE_BEVEL_BUTT"); }
            catch { type = BaseWeld.WeldTypeEnum.WELD_TYPE_FILLET; }
        }
        w.TypeAbove = type;
        w.SizeAbove = size;
        if (f[7] == "1" && type == BaseWeld.WeldTypeEnum.WELD_TYPE_FILLET)
        {
            w.TypeBelow = BaseWeld.WeldTypeEnum.WELD_TYPE_FILLET;
            w.SizeBelow = size;
        }
        w.ShopWeld = f[5] == "1";
        return w.Insert();
    }
}
"""
