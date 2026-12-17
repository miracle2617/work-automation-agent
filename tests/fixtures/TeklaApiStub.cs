// Minimal compile-time stand-ins for the Tekla Open API types used by the generated macro (tests only; no Tekla code).
using System;
using System.Collections;
namespace Tekla.Structures.Geometry3d
{
    public class Point { public double X, Y, Z; public Point() {} public Point(double x, double y, double z) { X = x; Y = y; Z = z; } }
    public class Vector : Point { public Vector() {} public Vector(double x, double y, double z) : base(x, y, z) {} }
    public class CoordinateSystem { public Point Origin; public Vector AxisX, AxisY; }
}
namespace Tekla.Structures.Model
{
    using Tekla.Structures.Geometry3d;
    public class Identifier { }
    public abstract class ModelObject
    {
        public Identifier Identifier = new Identifier();
        public virtual bool Insert() { return true; } public virtual bool Modify() { return true; }
        public virtual bool Delete() { return true; } public virtual bool Select() { return true; }
        public bool SetUserProperty(string n, string v) { return true; }
        public CoordinateSystem GetCoordinateSystem() { return new CoordinateSystem(); }
    }
    public class TransformationPlane { public TransformationPlane() {} public TransformationPlane(Point o, Vector x, Vector y) {} }
    public class WorkPlaneHandler
    {
        public TransformationPlane GetCurrentTransformationPlane() { return new TransformationPlane(); }
        public bool SetCurrentTransformationPlane(TransformationPlane p) { return true; }
    }
    public class Model
    {
        public bool GetConnectionStatus() { return true; }
        public WorkPlaneHandler GetWorkPlaneHandler() { return new WorkPlaneHandler(); }
        public bool CommitChanges() { return true; }
    }
    public class Profile { public string ProfileString; }
    public class Material { public string MaterialString; }
    public class NumberingSeries { public string Prefix; public int StartNumber; }
    public class Position
    {
        public enum PlaneEnum { MIDDLE, LEFT, RIGHT }
        public enum RotationEnum { FRONT, TOP, BACK, BELOW }
        public enum DepthEnum { MIDDLE, FRONT, BEHIND }
        public PlaneEnum Plane; public RotationEnum Rotation; public DepthEnum Depth; public double RotationOffset;
    }
    public class Solid { public Point MinimumPoint = new Point(), MaximumPoint = new Point(); }
    public abstract class Part : ModelObject
    {
        public Profile Profile = new Profile(); public Material Material = new Material();
        public string Name, Class, Finish;
        public NumberingSeries PartNumber = new NumberingSeries(), AssemblyNumber = new NumberingSeries();
        public Position Position = new Position();
        public Solid GetSolid() { return new Solid(); }
    }
    public class Beam : Part { public Point StartPoint, EndPoint; public Beam() {} public Beam(Point s, Point e) { StartPoint = s; EndPoint = e; } }
    public class Chamfer { }
    public class ContourPoint : Point { public ContourPoint(Point p, Chamfer c) {} }
    public class ContourPlate : Part { public bool AddContourPoint(ContourPoint p) { return true; } }
    public class Plane { public Point Origin; public Vector AxisX, AxisY; }
    public class Fitting : ModelObject { public Plane Plane; public ModelObject Father; }
    public class BooleanPart : ModelObject
    {
        public const string BooleanOperativeClassName = "BlOpCl";
        public enum BooleanTypeEnum { BOOLEAN_ADD, BOOLEAN_CUT, BOOLEAN_WELDPREP }
        public ModelObject Father; public BooleanTypeEnum Type;
        public bool SetOperativePart(Part p) { return true; }
    }
    public abstract class BoltGroup : ModelObject
    {
        public enum BoltTypeEnum { BOLT_TYPE_SITE, BOLT_TYPE_WORKSHOP }
        public enum BoltThreadInMaterialEnum { THREAD_IN_MATERIAL_YES, THREAD_IN_MATERIAL_NO }
        public enum BoltHoleTypeEnum { HOLE_TYPE_OVERSIZED, HOLE_TYPE_SLOTTED }
        public Part PartToBeBolted, PartToBoltTo; public Point FirstPosition, SecondPosition;
        public double BoltSize, CutLength, ExtraLength, Tolerance, SlottedHoleX, SlottedHoleY;
        public string BoltStandard; public BoltTypeEnum BoltType; public BoltThreadInMaterialEnum ThreadInMaterial;
        public BoltHoleTypeEnum HoleType; public bool Bolt, Washer1, Washer2, Washer3, Nut1, Nut2, Hole1, Hole2;
        public Position Position = new Position(); public ArrayList BoltPositions = new ArrayList();
        public bool AddOtherPartToBolt(Part p) { return true; }
    }
    public class BoltArray : BoltGroup { public void AddBoltDistX(double d) {} public void AddBoltDistY(double d) {} }
    public abstract class BaseWeld : ModelObject
    {
        public enum WeldTypeEnum { WELD_TYPE_NONE, WELD_TYPE_FILLET, WELD_TYPE_BEVEL_GROOVE_SINGLE_BEVEL_BUTT }
        public ModelObject MainObject, SecondaryObject; public WeldTypeEnum TypeAbove, TypeBelow;
        public double SizeAbove, SizeBelow; public bool ShopWeld;
    }
    public class Weld : BaseWeld { }
    public class Grid : ModelObject
    {
        public Point Origin; public string CoordinateX, CoordinateY, CoordinateZ, LabelX, LabelY, LabelZ;
        public double ExtensionLeftX, ExtensionRightX, ExtensionLeftY, ExtensionRightY;
    }
}
namespace Tekla.Structures.Model.Operations { public static class Operation { public static void DisplayPrompt(string s) { } } }
namespace Tekla.Structures.Catalogs
{
    public class LibraryProfileItem { public string ProfileName; }
    public class MaterialItem { public string MaterialName; }
    public class BoltItem { public string Standard; public double Size; }
    public class LibraryProfileItemEnumerator { public bool MoveNext() { return false; } public LibraryProfileItem Current; }
    public class MaterialItemEnumerator { public bool MoveNext() { return false; } public MaterialItem Current; }
    public class BoltItemEnumerator { public bool MoveNext() { return false; } public BoltItem Current; }
    public class CatalogHandler
    {
        public bool GetConnectionStatus() { return true; }
        public LibraryProfileItemEnumerator GetLibraryProfileItems() { return new LibraryProfileItemEnumerator(); }
        public MaterialItemEnumerator GetMaterialItems() { return new MaterialItemEnumerator(); }
        public BoltItemEnumerator GetBoltItems() { return new BoltItemEnumerator(); }
    }
}
namespace Tekla.Technology.Akit { public interface IScript { } }
