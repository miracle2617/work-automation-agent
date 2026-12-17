"""Claude-powered prompt interpretation (optional).

Free-form requests ("물류센터인데 지게차 다니니까 기둥 간격 넓게…") are turned into
the same BuildingSpec as the rule-based parser, via a single Claude call with a
JSON-schema constrained response. Any field Claude leaves null falls back to
the rule-based parse, so the result is always complete.

Credentials: ``ant auth login`` (recommended) or ``ANTHROPIC_API_KEY``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from agent.core.connector import ConfigurationError
from agent.tekla.nl_parser import parse_prompt
from agent.tekla.spec import BRACING_TYPES, USAGES, BuildingSpec

DEFAULT_MODEL = "claude-opus-5-5"


def _nullable(schema: dict[str, Any]) -> dict[str, Any]:
    return {"anyOf": [schema, {"type": "null"}]}


_NUM_LIST = {"type": "array", "items": {"type": "number"}}
SPEC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "name": _nullable({"type": "string"}),
        "structure_type": {"type": "string", "enum": ["braced_frame", "portal_frame"]},
        "usage": {"type": "string", "enum": list(USAGES)},
        "spans_x_m": _NUM_LIST,
        "spans_y_m": _NUM_LIST,
        "story_heights_m": _NUM_LIST,
        "eave_height_m": _nullable({"type": "number"}),
        "roof_slope": _nullable({"type": "number"}),
        "steel_grade": _nullable({"type": "string"}),
        "column_profile": _nullable({"type": "string"}),
        "girder_profile": _nullable({"type": "string"}),
        "beam_profile": _nullable({"type": "string"}),
        "brace_profile": _nullable({"type": "string"}),
        "rafter_profile": _nullable({"type": "string"}),
        "purlin_profile": _nullable({"type": "string"}),
        "secondary_beam_spacing_m": _nullable({"type": "number"}),
        "secondary_direction": {"type": "string", "enum": ["auto", "x", "y"]},
        "bracing": {"type": "string", "enum": list(BRACING_TYPES)},
        "connection": {"type": "string", "enum": ["shear_plate", "end_plate"]},
        "base": {"type": "string", "enum": ["pinned", "fixed"]},
        "live_load_kpa": _nullable({"type": "number"}),
        "dead_load_kpa": _nullable({"type": "number"}),
        "snow_load_kpa": _nullable({"type": "number"}),
        "wind_pressure_kpa": _nullable({"type": "number"}),
        "bolt_diameter": _nullable({"type": "integer", "enum": [16, 20, 22, 24]}),
        "wind_columns": {"type": "boolean"},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "name", "structure_type", "usage", "spans_x_m", "spans_y_m", "story_heights_m",
        "eave_height_m", "roof_slope", "steel_grade", "column_profile", "girder_profile",
        "beam_profile", "brace_profile", "rafter_profile", "purlin_profile",
        "secondary_beam_spacing_m", "secondary_direction", "bracing", "connection", "base",
        "live_load_kpa", "dead_load_kpa", "snow_load_kpa", "wind_pressure_kpa",
        "bolt_diameter", "wind_columns", "assumptions", "notes",
    ],
}

SYSTEM_PROMPT = """\
You are a senior Korean structural steel engineer. Convert a client's natural-language
request (Korean or English) into a design brief for an automatic Tekla Structures
steel model generator. Return only the JSON object the schema describes.

Conventions:
- Units: metres for lengths, kN/m^2 for loads. Plan X = the longer building direction
  (grid lines 1, 2, 3 ...), Y = the shorter one (grid lines A, B, C ...).
- spans_x_m / spans_y_m list every bay in order. If only an overall dimension is given,
  split it into equal practical bays: offices 7-9 m, retail 8-10 m, parking 8-8.5 m,
  multi-storey warehouses/factories 8-10 m. For a portal frame, spans_y_m is the clear
  frame span(s) across the building and spans_x_m are the frame spacings (6-8 m).
- structure_type: "portal_frame" for single-storey gable sheds (warehouse, factory,
  logistics, workshop, hangar) unless the user asks for floors; otherwise "braced_frame".
- story_heights_m: bottom storey first; empty list for a portal frame (use eave_height_m).
- roof_slope is rise/run (1/10 -> 0.1, 5 % -> 0.05, 3 deg -> 0.0524).
- bracing: "v" chevron, "x" cross, "single" diagonal, "none" for a moment frame
  (then connection = "end_plate").
- Profiles as KS H-sections, e.g. "H-400x200x8x13"; null when the user did not name one.
- Use null for any value the user did not state and you cannot infer with confidence;
  the generator applies Korean code (KDS) defaults for nulls.
- assumptions: short Korean sentences, one per inferred or defaulted design decision.
- notes: short Korean sentences for requested features the generator cannot model
  (cranes, basements, stairs, facades, concrete) so the engineer can follow up.
"""


def credentials_available(settings: Any | None = None) -> bool:
    getter = settings.get if settings is not None else os.environ.get
    if getter("ANTHROPIC_API_KEY") or getter("ANTHROPIC_AUTH_TOKEN"):
        return True
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "anthropic"
    return config.exists() and any(config.iterdir())


def _mm_list(values: list[float] | None) -> list[float]:
    return [float(v) * 1000 for v in values or [] if v and v > 0]


def spec_from_llm_json(data: dict[str, Any], prompt: str, base: BuildingSpec | None = None) -> BuildingSpec:
    """Merge Claude's JSON (metres) over the rule-based parse (millimetres)."""
    spec = base or parse_prompt(prompt)
    spec.parser = "claude"
    spec.structure_type = data.get("structure_type") or spec.structure_type
    spec.usage = data.get("usage") or spec.usage
    if data.get("name"):
        spec.name = data["name"]
    if _mm_list(data.get("spans_x_m")):
        spec.spans_x = _mm_list(data["spans_x_m"])
    if _mm_list(data.get("spans_y_m")):
        spec.spans_y = _mm_list(data["spans_y_m"])
    if _mm_list(data.get("story_heights_m")):
        spec.story_heights = _mm_list(data["story_heights_m"])
    if data.get("eave_height_m"):
        spec.eave_height = float(data["eave_height_m"]) * 1000
    if data.get("roof_slope"):
        spec.roof_slope = float(data["roof_slope"])
    for key in (
        "steel_grade", "column_profile", "girder_profile", "beam_profile",
        "brace_profile", "rafter_profile", "purlin_profile",
    ):
        if data.get(key):
            setattr(spec, key, data[key])
    if data.get("secondary_beam_spacing_m"):
        spec.secondary_beam_spacing = float(data["secondary_beam_spacing_m"]) * 1000
    for key in ("secondary_direction", "bracing", "connection", "base"):
        if data.get(key):
            setattr(spec, key, data[key])
    mapping = {
        "live_load_kpa": "live_load",
        "snow_load_kpa": "snow_load",
        "wind_pressure_kpa": "wind_pressure",
    }
    for src, dst in mapping.items():
        if data.get(src) is not None:
            setattr(spec, dst, float(data[src]))
    if data.get("dead_load_kpa") is not None:
        if spec.structure_type == "portal_frame":
            spec.roof_dead_load = float(data["dead_load_kpa"])
        else:
            spec.dead_load = float(data["dead_load_kpa"])
    if data.get("bolt_diameter"):
        spec.bolt_diameter = int(data["bolt_diameter"])
    if "wind_columns" in data:
        spec.wind_columns = bool(data["wind_columns"])
    spec.assumptions = list(data.get("assumptions") or [])
    spec.notes = list(dict.fromkeys(list(data.get("notes") or []) + spec.notes))
    from agent.tekla.catalog import find_h

    for key in ("column_profile", "girder_profile", "beam_profile", "brace_profile", "rafter_profile", "purlin_profile"):
        value = getattr(spec, key)
        if value:
            profile = find_h(value)
            setattr(spec, key, profile.name if profile else None)
    return spec.normalized()


def parse_with_claude(prompt: str, model: str | None = None, effort: str = "medium") -> BuildingSpec:
    try:
        import anthropic
    except ImportError as exc:
        raise ConfigurationError(
            "anthropic 패키지가 없습니다. pip install anthropic 후 다시 실행하세요."
        ) from exc

    client = anthropic.Anthropic()
    try:
        response = client.beta.messages.create(
            model=model or os.environ.get("TEKLA_AGENT_MODEL", DEFAULT_MODEL),
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=SYSTEM_PROMPT,
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": SPEC_SCHEMA},
            },
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.AuthenticationError as exc:
        raise ConfigurationError(
            "Claude 인증에 실패했습니다. 터미널에서 `ant auth login`을 실행하거나 "
            ".env에 ANTHROPIC_API_KEY를 설정하세요."
        ) from exc
    except anthropic.APIConnectionError as exc:
        raise RuntimeError(f"Claude API 연결 실패: {exc}") from exc
    except anthropic.APIStatusError as exc:
        raise RuntimeError(f"Claude API 오류({exc.status_code}): {exc.message}") from exc

    if response.stop_reason == "refusal":
        raise RuntimeError("Claude가 요청을 처리하지 않았습니다(refusal).")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Claude 응답이 max_tokens에서 잘렸습니다.")
    text = next((b.text for b in response.content if b.type == "text"), "")
    data = json.loads(text)
    return spec_from_llm_json(data, prompt)
