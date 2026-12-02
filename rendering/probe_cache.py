"""REN-NEW-001: invocation-local reuse of successful source technical checks."""
from __future__ import annotations


class AssetChangedDuringProbe(ValueError):
    pass


def probe_source(path, sha256, *, cache, probe, decode_errors, hash_file, decode=True):
    """Reuse only the same resolved source path and measured bytes in this invocation.

    Callers hash every manifest entry independently. A filename/declared hash is
    never enough. Keep the cache local to one validation call, so a new checker,
    runtime or render cannot inherit stale evidence. Do not cache failures.
    """
    key = (path.resolve(), sha256, bool(decode))
    if key in cache:
        return cache[key], [], True
    info = probe(path)
    errors = decode_errors(path) if decode else []
    if hash_file(path) != sha256:
        raise AssetChangedDuringProbe('Source bytes changed during technical verification')
    if not errors:
        cache[key] = info
    return info, errors, False
