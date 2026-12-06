"""UNFLAT automatic decomposition: generated video -> editable, non-destructive layer project.

    from decompose import auto_decompose, decompose_video, decompose_render
    from decompose import edit, undo, redo, materialize, composite, export

Owner: Coder@Damir. Reuses rendering/ (decode, encode, final render + QC) and, for the paid path,
Kristina's semantic/ SAM-3 and VOID adapters. See decompose/CONTRACT.md.
"""

from .compose import composite, export
from .discover import BudgetError, FalDiscoverer, LocalDiscoverer
from .pipeline import VERSION as __version__
from .pipeline import auto_decompose, decompose_render, decompose_video
from .project import SCHEMA, EditError, edit, load_project, materialize, redo, save_project, undo

__all__ = ["auto_decompose", "decompose_video", "decompose_render", "composite", "export", "edit", "undo", "redo",
           "materialize", "load_project", "save_project", "EditError", "LocalDiscoverer", "FalDiscoverer",
           "BudgetError", "SCHEMA", "__version__"]
