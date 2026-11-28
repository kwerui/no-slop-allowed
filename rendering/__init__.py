"""UNFLAT / AI Slon rendering pipeline.

storyboard.json + assets.json -> timeline.json -> final MP4 + render.json

Public interface (everything else is internal):

    from rendering import render_storyboard, RenderArtifact, RenderingError
    from rendering import run_batch, load_jobs, offline_preview_profile   # batch runner / preview profile

The renderer only depends on the JSON contracts documented in rendering/README.md,
never on the internals of creative/, semantic/, vision/, core/ or agent/.
"""

__version__ = "0.3.0"
SCHEMA_VERSION = "0.1"

from .api import ARTIFACT_SCHEMA, RenderArtifact, render_storyboard  # noqa: E402
from .errors import (  # noqa: E402
    CompileError, FeatureUnavailable, ManifestError, ProbeError, RenderFailed, RenderingError, RenderTimeout,
    ToolNotFound,
)
from .batch import BATCH_SCHEMA, ProfileError, load_jobs, offline_preview_profile, run_batch  # noqa: E402

__all__ = [
    "render_storyboard", "RenderArtifact", "ARTIFACT_SCHEMA", "RenderingError", "CompileError", "ManifestError",
    "ProbeError", "RenderFailed", "RenderTimeout", "ToolNotFound", "FeatureUnavailable", "__version__",
    "run_batch", "load_jobs", "offline_preview_profile", "ProfileError", "BATCH_SCHEMA",
]
