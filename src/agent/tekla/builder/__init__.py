"""3D model builders: turn a DesignResult into a detailed SteelModel."""

from __future__ import annotations

from agent.tekla.design import DesignResult
from agent.tekla.model import SteelModel


def build_model(res: DesignResult) -> SteelModel:
    if res.spec.structure_type == "portal_frame":
        from agent.tekla.builder.portal_frame import build_portal_frame

        model = build_portal_frame(res)
    else:
        from agent.tekla.builder.braced_frame import build_braced_frame

        model = build_braced_frame(res)
    model.number()
    return model


__all__ = ["build_model"]
