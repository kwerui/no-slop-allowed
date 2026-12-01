"""Source-safe file publication and streaming hashes (SEM-009, VIS-021, BE-037, CORE-018).

* `sha256_file` streams; it never reads a whole video into memory.
* `assert_not_alias(dst, *sources)` refuses an output that is (or links to) one of its inputs: same path,
  hard link, symbolic link or junction all resolve to the same file identity.
* `publish(tmp, dst, sources=...)` verifies the temporary result is non-empty, re-checks aliasing and
  atomically replaces `dst`; the temporary file is removed on failure. Inputs are never touched.
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import tempfile
from pathlib import Path

CHUNK = 1024 * 1024


class SourceAliasError(ValueError):
    """The output path would overwrite (or alias) one of the operation's inputs."""


def sha256_file(path: str | Path, *, chunk: int = CHUNK) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def _same(a: Path, b: Path) -> bool:
    try:
        if a.resolve() == b.resolve():
            return True
    except OSError:
        pass
    try:
        return a.exists() and b.exists() and os.path.samefile(a, b)
    except OSError:
        return False


def assert_not_alias(dst: str | Path, *sources: str | Path | None) -> None:
    d = Path(dst)
    for s in sources:
        if s is None:
            continue
        if _same(d, Path(s)):
            raise SourceAliasError(f"output {d.name} aliases input {Path(s).name}; refusing to overwrite a source")


def temp_beside(dst: str | Path, suffix: str | None = None) -> Path:
    """A fresh temporary path in dst's directory (same filesystem, so os.replace is atomic)."""
    d = Path(dst)
    d.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{d.stem}.", suffix=suffix if suffix is not None else d.suffix,
                                dir=d.parent)
    os.close(fd)
    return Path(name)


def publish(tmp: str | Path, dst: str | Path, *, sources: tuple = (), min_bytes: int = 1) -> Path:
    tmp, dst = Path(tmp), Path(dst)
    try:
        assert_not_alias(dst, *sources)
        size = tmp.stat().st_size
        if size < min_bytes:
            raise ValueError(f"refusing to publish {dst.name}: result has {size} bytes")
        os.replace(tmp, dst)
        return dst
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
