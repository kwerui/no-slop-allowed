"""UNFLAT / AI Slon rendering pipeline.

storyboard.json + assets.json -> timeline.json -> final MP4 + render.json

Public interface (everything else is internal):

    from rendering import render_storyboard, RenderArtifact, RenderingError

The renderer only depends on the JSON contracts documented in rendering/README.md,
never on the internals of creative/, semantic/, vision/, core/ or agent/.
"""

__version__ = "0.2.0"
SCHEMA_VERSION = "0.1"

from .api import ARTIFACT_SCHEMA, RenderArtifact, render_storyboard  # noqa: E402
from .errors import (  # noqa: E402
    CompileError, FeatureUnavailable, ManifestError, ProbeError, RenderFailed, RenderingError, RenderTimeout,
    ToolNotFound,
)

__all__ = [
    "render_storyboard", "RenderArtifact", "ARTIFACT_SCHEMA", "RenderingError", "CompileError", "ManifestError",
    "ProbeError", "RenderFailed", "RenderTimeout", "ToolNotFound", "FeatureUnavailable", "__version__",
]
