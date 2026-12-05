"""Immutable prompt history (HAPE-013). Content-addressed, atomically written, verified on every read.

Layout inside a run/creative work directory:
    prompt_manifest.json                 append-only index (rewritten atomically, entries never dropped)
    prompt_intent/<hash>.json            IntentManifest
    prompt_versions/<hash>.json          PromptVersion (hash excludes created_at)
    prompt_verification/<hash>.json      IntentVerification
    compiled_requests/<hash>.json        CompiledPrompt
    prompt_preferences/<hash>.json       PreferenceRecord
A file whose content does not reproduce its name, or whose schema differs, fails closed. Existing files are never
overwritten; an identical re-save is a verified reuse.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from core.fileops import sha256_file, temp_beside

from .schemas import (CompiledPrompt, IntentManifest, IntentVerification, PreferenceRecord, PromptArtifactRef, PromptPatch,
                      PromptVersion)

KINDS = {"intent": ("prompt_intent", IntentManifest), "version": ("prompt_versions", PromptVersion),
         "verification": ("prompt_verification", IntentVerification), "compiled": ("compiled_requests", CompiledPrompt),
         "preference": ("prompt_preferences", PreferenceRecord), "patch": ("prompt_patches", PromptPatch)}
INDEX = "prompt_manifest.json"
MAX_RECORD_BYTES = 2 * 1024 * 1024


class HistoryError(ValueError):
    pass


def _kind_of(record) -> str:
    for kind, (_, cls) in KINDS.items():
        if isinstance(record, cls):
            return kind
    raise HistoryError(f"unsupported record type {type(record).__name__}")


def _hash(record) -> str:
    from core.lineage import canonical_hash
    return record.content_hash() if hasattr(record, "content_hash") else canonical_hash(record)


# Concurrent shot workers (threads) update the one index: every read-modify-write holds this lock, so no entry or
# lifecycle transition is lost and Windows never sees a replace racing a reader of the same file.
_INDEX_LOCK = threading.RLock()
_REPLACE_TRIES = 8


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = temp_beside(path)
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(_REPLACE_TRIES):         # bounded: a transient Windows sharing lock (scanner, reader)
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == _REPLACE_TRIES - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()


def save(record, *, workdir: str | Path, deadline=None) -> PromptArtifactRef:
    if deadline is not None and deadline.remaining() <= 0:
        raise HistoryError("deadline exhausted before saving prompt history")
    kind = _kind_of(record)
    folder, _ = KINDS[kind]
    root = Path(workdir).resolve()
    h = _hash(record)
    rel = f"{folder}/{h}.json"
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(record.model_dump(mode="json"), sort_keys=True, ensure_ascii=False, indent=1).encode("utf-8")
    if path.exists():
        existing = load(kind, h, workdir=root)          # verifies content hash; created_at may legitimately differ
        if _hash(existing) != h:
            raise HistoryError(f"{rel}: stored content does not match its hash")
    else:
        _atomic_write(path, data)
    ref = PromptArtifactRef(kind=kind, content_hash=h, relpath=rel, bytes_sha256=sha256_file(path))
    _index(root, ref, record)
    return ref


def save_version(version: PromptVersion, *, workdir, deadline=None) -> PromptArtifactRef:
    return save(version, workdir=workdir, deadline=deadline)


def load(kind: str, content_hash: str, *, workdir: str | Path):
    if kind not in KINDS or not isinstance(content_hash, str) or len(content_hash) != 64 or \
            any(c not in "0123456789abcdef" for c in content_hash):
        raise HistoryError("invalid kind or hash")
    folder, cls = KINDS[kind]
    path = Path(workdir).resolve() / folder / f"{content_hash}.json"
    if not path.is_file() or path.stat().st_size > MAX_RECORD_BYTES:
        raise HistoryError(f"{kind} {content_hash[:12]} missing or oversized")
    try:
        record = cls.model_validate(json.loads(path.read_bytes().decode("utf-8")))
    except (ValueError, UnicodeDecodeError) as e:
        raise HistoryError(f"{kind} {content_hash[:12]} is corrupt or a different schema version: {e}") from e
    if _hash(record) != content_hash:
        raise HistoryError(f"{kind} {content_hash[:12]}: content does not reproduce its hash")
    return record


def load_version(content_hash: str, *, workdir) -> PromptVersion:
    return load("version", content_hash, workdir=workdir)


def lineage(content_hash: str, *, workdir) -> list[PromptVersion]:
    """Version and every ancestor, newest first; each verified by hash."""
    out, seen = [], set()
    h = content_hash
    while h:
        if h in seen:
            raise HistoryError("prompt lineage cycle")
        seen.add(h)
        v = load_version(h, workdir=workdir)
        out.append(v)
        h = v.parent_hash
    return out


def _index(root: Path, ref: PromptArtifactRef, record) -> None:
    with _INDEX_LOCK:
        _index_locked(root, ref, record)


def _index_locked(root: Path, ref: PromptArtifactRef, record) -> None:
    path = root / INDEX
    entries = json.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []
    if any(e["kind"] == ref.kind and e["content_hash"] == ref.content_hash for e in entries):
        return
    entry = {"kind": ref.kind, "content_hash": ref.content_hash, "relpath": ref.relpath}
    if isinstance(record, PromptVersion):
        # BUG-23: explicit lifecycle; saving a version only makes it PREPARED, never rejected
        entry.update(parent_hash=record.parent_hash, shot_id=record.shot_id, stage=record.stage, state="prepared")
    _atomic_write(path, json.dumps({"schema_version": "unflat.prompt/1", "entries": [*entries, entry]},
                                   indent=1, sort_keys=True).encode("utf-8"))


VERSION_STATES = ("prepared", "rejected")


def set_version_state(content_hash: str, state: str, *, workdir, reason: str = "") -> None:
    """Record a version's lifecycle transition (BUG-23), durably and append-only in its transitions."""
    if state not in VERSION_STATES:
        raise HistoryError(f"unknown version state {state!r}")
    with _INDEX_LOCK:
        _set_version_state(content_hash, state, Path(workdir).resolve(), reason)


def _set_version_state(content_hash: str, state: str, root: Path, reason: str) -> None:
    path = root / INDEX
    entries = json.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []
    hit = [e for e in entries if e["kind"] == "version" and e["content_hash"] == content_hash]
    if not hit:
        raise HistoryError(f"version {content_hash[:12]} is not in the history index")
    for e in hit:
        e["state"] = state
        e.setdefault("transitions", []).append({"state": state, "reason": str(reason)[:300]})
    _atomic_write(path, json.dumps({"schema_version": "unflat.prompt/1", "entries": entries},
                                   indent=1, sort_keys=True).encode("utf-8"))


def rejected_versions(workdir, shot_id: str, stage: str) -> frozenset[str]:
    """Versions explicitly rejected for this shot stage. A version without a state predates the lifecycle and
    was only prepared: it is reusable, never presumed rejected."""
    return frozenset(e["content_hash"] for e in index(workdir) if e["kind"] == "version" and
                     e.get("shot_id") == shot_id and e.get("stage") == stage and e.get("state") == "rejected")


def index(workdir) -> list[dict]:
    path = Path(workdir).resolve() / INDEX
    with _INDEX_LOCK:
        return json.loads(path.read_text(encoding="utf-8"))["entries"] if path.exists() else []
