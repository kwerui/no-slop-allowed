"""HAPE structured prompting (`unflat.prompt/1`). Disabled by default; see docs/research/hape/CONTRACT.md."""
from .history import load_version, save, save_version
from .intent import extract_atoms, validate_intent_manifest
from .patch import PatchRejected, apply_patch
from .preferences import export_pairs, record_preference
from .schemas import PROMPT_SCHEMA
from .verify import JudgeRoute, verify_deterministic, verify_semantic

__all__ = ["PROMPT_SCHEMA", "extract_atoms", "validate_intent_manifest", "verify_deterministic", "verify_semantic",
           "JudgeRoute", "apply_patch", "PatchRejected", "save", "save_version", "load_version",
           "record_preference", "export_pairs"]
