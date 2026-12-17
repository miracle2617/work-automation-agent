"""Aggregated quantity tables shared by the Excel BOM and the design report."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from agent.tekla.model import SteelModel

ROLE_KO = {
    "column": "기둥",
    "wind_column": "샛기둥(박공벽)",
    "girder": "큰보",
    "beam": "보",
    "rafter": "라프터",
    "strut": "스트럿/처마도리",
    "brace": "가새",
    "rod": "환봉 가새",
    "turnbuckle": "턴버클",
    "purlin": "중도리",
    "girt": "띠장(거트)",
    "anchor": "앵커볼트",
    "base_plate": "베이스플레이트",
    "cap_plate": "캡플레이트",
    "end_plate": "엔드플레이트",
    "shear_tab": "전단 플레이트",
    "gusset": "거셋플레이트",
    "splice_plate": "이음판",
    "filler": "필러",
    "stiffener": "스티프너",
    "haunch_web": "헌치 웨브",
    "haunch_flange": "헌치 플랜지",
    "fin_plate": "핀 플레이트",
    "rod_tab": "환봉 탭",
    "seat_plate": "받침판",
    "nut": "너트",
    "washer": "와셔",
}


def role_ko(role: str) -> str:
    return ROLE_KO.get(role, role)


@dataclass
class PartRow:
    mark: str
    name: str
    role: str
    description: str
    material: str
    length: float
    count: int
    unit_weight: float
    area_m2: float

    @property
    def total_weight(self) -> float:
        return self.unit_weight * self.count


def part_rows(model: SteelModel) -> list[PartRow]:
    groups: dict[str, list] = defaultdict(list)
    for p in model.parts.values():
        groups[p.mark or p.uid].append(p)
    rows = []
    for mark, ps in groups.items():
        p = ps[0]
        rows.append(PartRow(mark, p.name, p.role, p.description(), p.material, p.length, len(ps), p.weight, p.area_m2))
    rows.sort(key=lambda r: (_mark_key(r.mark)))
    return rows


def _mark_key(mark: str) -> tuple:
    head = mark.rstrip("0123456789")
    tail = mark[len(head):]
    return (head.lower(), head, int(tail) if tail.isdigit() else 0)


@dataclass
class AssemblyRow:
    mark: str
    main_mark: str
    name: str
    role: str
    description: str
    count: int
    parts: int
    length: float
    unit_weight: float

    @property
    def total_weight(self) -> float:
        return self.unit_weight * self.count


def assembly_rows(model: SteelModel) -> list[AssemblyRow]:
    groups: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for main, members in model.assemblies().items():
        groups[model.parts[main].assembly_mark].append((main, members))
    rows = []
    for mark, items in groups.items():
        main, members = items[0]
        mp = model.parts[main]
        w = sum(model.parts[u].weight for u in members)
        rows.append(AssemblyRow(mark, mp.mark, mp.name, mp.role, mp.description(), len(items), len(members), mp.length, w))
    rows.sort(key=lambda r: _mark_key(r.mark))
    return rows


@dataclass
class BoltRow:
    size: str
    length: float
    grade: str
    site: bool
    count: int
    groups: int


def bolt_rows(model: SteelModel) -> list[BoltRow]:
    c: Counter = Counter()
    g: Counter = Counter()
    for b in model.bolts:
        if b.kind != "bolt":
            continue
        key = (b.diameter, b.length, b.grade, b.site)
        c[key] += b.count
        g[key] += 1
    rows = [BoltRow(f"M{d}", L, gr, site, n, g[(d, L, gr, site)]) for (d, L, gr, site), n in c.items()]
    rows.sort(key=lambda r: (int(r.size[1:]), r.length, not r.site))
    return rows


def anchor_rows(model: SteelModel) -> list[tuple[str, float, int]]:
    c: Counter = Counter()
    for p in model.parts.values():
        if p.role == "anchor" and p.profile is not None:
            c[(f"M{p.profile.h:g}", round(p.length))] += 1
    return [(s, L, n) for (s, L), n in sorted(c.items())]


@dataclass
class WeldRow:
    kind: str
    size: float
    shop: bool
    count: int
    length_m: float


def weld_rows(model: SteelModel) -> list[WeldRow]:
    c: Counter = Counter()
    length: dict = defaultdict(float)
    for w in model.welds:
        key = (w.kind, w.size, w.shop)
        c[key] += 1
        length[key] += w.length * (2 if w.both_sides and w.kind == "fillet" else 1) / 1000
    rows = [WeldRow(k, s, shop, n, length[(k, s, shop)]) for (k, s, shop), n in c.items()]
    rows.sort(key=lambda r: (not r.shop, r.kind, r.size))
    return rows


def connection_rows(model: SteelModel) -> list[tuple[str, str, int]]:
    c: Counter = Counter((cn.kind, cn.description) for cn in model.connections)
    return [(k, d, n) for (k, d), n in sorted(c.items(), key=lambda t: (t[0][0], -t[1]))]


def weight_by_role(model: SteelModel) -> list[tuple[str, int, float]]:
    n: Counter = Counter()
    w: dict = defaultdict(float)
    for p in model.parts.values():
        n[p.role] += 1
        w[p.role] += p.weight
    return sorted(((r, n[r], w[r]) for r in n), key=lambda t: -t[2])


def paint_area(model: SteelModel) -> float:
    return sum(p.area_m2 for p in model.parts.values() if p.role not in ("anchor", "nut", "washer"))
