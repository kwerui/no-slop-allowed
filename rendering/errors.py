"""Error types. Every error carries a machine-readable code for core."""


class RenderingError(Exception):
    code = "rendering_error"
    exit_code = 1

    def __init__(self, message: str, *, details=None):
        super().__init__(message)
        self.details = details or []

    def to_dict(self) -> dict:
        return {"code": self.code, "message": str(self), "details": self.details}


class ToolNotFound(RenderingError):
    code = "tool_not_found"
    exit_code = 3


class ManifestError(RenderingError):
    code = "invalid_manifest"
    exit_code = 2


class CompileError(RenderingError):
    code = "compile_failed"
    exit_code = 2


class ProbeError(RenderingError):
    code = "probe_failed"
    exit_code = 2


class RenderFailed(RenderingError):
    code = "render_failed"
    exit_code = 4


class RenderTimeout(RenderingError):
    code = "timeout"
    exit_code = 6


class FeatureUnavailable(RenderingError):
    code = "feature_unavailable"
    exit_code = 3
