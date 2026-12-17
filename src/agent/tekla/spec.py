"""BuildingSpec: the structured design brief extracted from a natural-language prompt.

All lengths are millimetres (Tekla's native unit); loads are kN/m^2.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

STRUCTURE_TYPES = ("braced_frame", "portal_frame")
BRACING_TYPES = ("v", "x", "single", "none")
CONNECTION_TYPES = ("shear_plate", "end_plate")
BASE_TYPES = ("pinned", "fixed")
USAGES = (
    "office",
    "residential",
    "retail",
    "school",
    "warehouse",
    "factory",
    "parking",
    "hospital",
)

# KDS 41 10 15 기본 등분포 활하중 (kN/m^2)
LIVE_LOADS = {
    "office": 2.5,
    "residential": 2.0,
    "retail": 4.0,
    "school": 3.0,
    "warehouse": 6.0,
    "factory": 6.0,
    "parking": 3.0,
    "hospital": 3.0,
}

USAGE_KO = {
    "office": "사무소",
    "residential": "주거",
    "retail": "판매시설",
    "school": "학교",
    "warehouse": "창고",
    "factory": "공장",
    "parking": "주차장",
    "hospital": "병원",
}


@dataclass
class BuildingSpec:
    name: str = "철골 구조물"
    structure_type: str = "braced_frame"
    usage: str = "office"
    spans_x: list[float] = field(default_factory=lambda: [8000.0, 8000.0, 8000.0])
    spans_y: list[float] = field(default_factory=lambda: [7000.0, 7000.0])
    story_heights: list[float] = field(default_factory=lambda: [4500.0, 4000.0, 4000.0])
    eave_height: float = 8000.0
    roof_slope: float = 0.1
    steel_grade: str = "SS275"
    column_profile: str | None = None
    girder_profile: str | None = None
    beam_profile: str | None = None
    brace_profile: str | None = None
    rafter_profile: str | None = None
    purlin_profile: str | None = None
    secondary_beam_spacing: float = 3300.0
    secondary_direction: str = "auto"
    bracing: str = "v"
    braced_bays: str = "auto"
    connection: str = "shear_plate"
    base: str = "pinned"
    dead_load: float = 5.0
    live_load: float | None = None
    roof_dead_load: float | None = None
    roof_live_load: float = 1.0
    snow_load: float = 0.5
    wind_pressure: float = 1.0
    seismic_s: float = 0.22
    site_class: str = "S4"
    max_piece_length: float = 12000.0
    purlin_spacing: float = 1500.0
    girt_spacing: float = 1800.0
    wind_columns: bool = True
    bolt_diameter: int | None = None
    concrete_fc: float = 24.0
    notes: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    source_prompt: str = ""
    parser: str = "rules"

    # ------------------------------------------------------------ derived
    @property
    def n_stories(self) -> int:
        return 1 if self.structure_type == "portal_frame" else len(self.story_heights)

    @property
    def length_x(self) -> float:
        return sum(self.spans_x)

    @property
    def length_y(self) -> float:
        return sum(self.spans_y)

    @property
    def total_height(self) -> float:
        if self.structure_type == "portal_frame":
            return self.eave_height + self.length_y / 2 * self.roof_slope
        return sum(self.story_heights)

    @property
    def floor_live_load(self) -> float:
        return self.live_load if self.live_load is not None else LIVE_LOADS.get(self.usage, 2.5)

    @property
    def roof_dl(self) -> float:
        if self.roof_dead_load is not None:
            return self.roof_dead_load
        return 0.6 if self.structure_type == "portal_frame" else self.dead_load

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BuildingSpec":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        spec = cls(**{k: v for k, v in data.items() if k in known})
        return spec.normalized()

    # ------------------------------------------------------------ validation
    def normalized(self) -> "BuildingSpec":
        """Clamp to buildable ranges and record every adjustment as a note."""
        fixes: list[str] = []

        def clamp(label: str, value: float, lo: float, hi: float) -> float:
            if value < lo or value > hi:
                new = min(max(value, lo), hi)
                fixes.append(f"{label} {value:g} → {new:g} (허용 범위 {lo:g}~{hi:g})")
                return new
            return value

        if self.structure_type not in STRUCTURE_TYPES:
            fixes.append(f"구조형식 '{self.structure_type}' → braced_frame")
            self.structure_type = "braced_frame"
        if self.usage not in USAGES:
            self.usage = "warehouse" if self.structure_type == "portal_frame" else "office"
        if self.bracing not in BRACING_TYPES:
            self.bracing = "v"
        if self.connection not in CONNECTION_TYPES:
            self.connection = "shear_plate"
        if self.base not in BASE_TYPES:
            self.base = "pinned"
        if self.secondary_direction not in ("auto", "x", "y"):
            self.secondary_direction = "auto"

        portal = self.structure_type == "portal_frame"
        max_bay = 12000.0 if portal else 15000.0
        self.spans_x = [round(clamp("X 경간", float(s), 3000.0, max_bay)) for s in self.spans_x] or [8000.0]
        if portal:
            self.spans_y = [round(clamp("골조 스팬", float(s), 6000.0, 50000.0)) for s in self.spans_y] or [24000.0]
            self.eave_height = round(clamp("처마높이", float(self.eave_height), 3500.0, 20000.0))
            self.roof_slope = clamp("지붕경사", float(self.roof_slope), 0.03, 0.6)
            self.story_heights = [self.eave_height]
        else:
            self.spans_y = [round(clamp("Y 경간", float(s), 3000.0, 15000.0)) for s in self.spans_y] or [7000.0]
            self.story_heights = [
                round(clamp("층고", float(h), 2700.0, 10000.0)) for h in self.story_heights
            ] or [4000.0]
            if len(self.story_heights) > 30:
                fixes.append(f"층수 {len(self.story_heights)} → 30 (예비설계 범위)")
                self.story_heights = self.story_heights[:30]
        if len(self.spans_x) > 20:
            self.spans_x = self.spans_x[:20]
            fixes.append("X 경간 수를 20개로 제한")
        if len(self.spans_y) > 12:
            self.spans_y = self.spans_y[:12]
            fixes.append("Y 경간 수를 12개로 제한")
        self.secondary_beam_spacing = clamp("작은보 최대간격", float(self.secondary_beam_spacing), 1500.0, 5000.0)
        self.purlin_spacing = clamp("중도리 간격", float(self.purlin_spacing), 800.0, 2500.0)
        self.girt_spacing = clamp("띠장 간격", float(self.girt_spacing), 900.0, 2500.0)
        self.max_piece_length = clamp("최대 부재길이", float(self.max_piece_length), 6000.0, 18000.0)
        if self.bolt_diameter not in (None, 16, 20, 22, 24):
            fixes.append(f"볼트 M{self.bolt_diameter} → 자동 선정")
            self.bolt_diameter = None
        if portal and self.bracing == "v":
            self.bracing = "x"
        if self.connection == "end_plate" and self.bracing == "none" and not portal:
            if "Y방향은 가새골조로 안정성 확보" not in self.notes:
                self.notes.append("Y방향은 가새골조로 안정성 확보")
        self.notes.extend(f for f in fixes if f not in self.notes)
        return self

    def summary_ko(self) -> str:
        if self.structure_type == "portal_frame":
            width = f"스팬 {self.length_y/1000:g} m"
            if len(self.spans_y) > 1:
                width += f" (중간기둥 {len(self.spans_y) - 1}열, {' + '.join(f'{s/1000:g}' for s in self.spans_y)} m)"
            return (
                f"단층 박공 라멘({USAGE_KO.get(self.usage, self.usage)}) — {width}, "
                f"길이 {self.length_x/1000:g} m ({len(self.spans_x)}칸), 처마높이 {self.eave_height/1000:g} m, "
                f"지붕경사 {self.roof_slope:.3g}, 강종 {self.steel_grade}"
            )
        return (
            f"{self.n_stories}층 철골 {'가새골조' if self.bracing != 'none' else '모멘트골조'}"
            f"({USAGE_KO.get(self.usage, self.usage)}) — X {self.length_x/1000:g} m ({len(self.spans_x)}경간), "
            f"Y {self.length_y/1000:g} m ({len(self.spans_y)}경간), 높이 {self.total_height/1000:g} m, 강종 {self.steel_grade}"
        )
