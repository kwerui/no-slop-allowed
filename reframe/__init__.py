"""UNFLAT reframe: AI Expand (generative outpainting) and Intelligent Stabilise, independently callable
and composable (Expand + Stabilise). Owner: Rendering@Damir. See reframe/README.md.

    from reframe import ai_expand, intelligent_stabilise, expand_stabilise, EditStack
"""

from .api import EditStack, intelligent_stabilise, invert_expand
from .combined import expand_stabilise
from .expand import ai_expand, resolve_canvas
from .geometry import Canvas, Margins, canvas_for_aspect, canvas_from_margins, required_margins
from .providers import (FixtureProvider, FluxPlateOutpaint, LtxOutpaint, LumaReframe, PaidApproval,
                        PaidInferenceNotApproved, ProviderUnavailable, validate_arguments)
from .stabilise import apply_stabilise, camera_jitter, plan_stabilise

__all__ = ["ai_expand", "intelligent_stabilise", "expand_stabilise", "EditStack", "invert_expand", "resolve_canvas",
           "Canvas", "Margins", "canvas_for_aspect", "canvas_from_margins", "required_margins", "LtxOutpaint",
           "LumaReframe", "FluxPlateOutpaint", "FixtureProvider", "PaidApproval", "PaidInferenceNotApproved",
           "ProviderUnavailable", "validate_arguments", "plan_stabilise", "apply_stabilise", "camera_jitter"]
