"""Bounded HTTPS downloads (SEM-007, VIS-008, CR-009 support).

`fetch(url, dst, ...)`:
  * HTTPS only; every redirect target is re-checked against the same scheme/host allowlist;
  * one absolute allowance for the whole transfer (connect + every read), not a per-socket timeout;
  * a hard byte limit (declared Content-Length and actual bytes), streamed to a temporary file with an
    incremental SHA-256; atomic publication only after the transfer completed and (optionally) the hash
    matched;
  * URLs in errors and results are redacted (query strings carry signatures).
"""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .deadline import Deadline, DeadlineExceeded
from .fileops import publish, temp_beside

DEFAULT_MAX_BYTES = 512 * 1024 * 1024
DEFAULT_ALLOWED_HOSTS = ("fal.media", "fal.run", "fal.ai", "storage.googleapis.com")


class FetchError(RuntimeError):
    pass


class TransientFetchError(FetchError):
    """A read-only transfer can safely be retried without repeating generation."""


def safe_url(url: str) -> str:
    """scheme://host/path without query or fragment (signatures, tokens)."""
    p = urllib.parse.urlsplit(str(url))
    return urllib.parse.urlunsplit((p.scheme, p.hostname or "", p.path, "", ""))


def host_allowed(url: str, allowed_hosts: tuple[str, ...] | None) -> bool:
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname:
        return False
    if allowed_hosts is None:
        return True
    h = p.hostname.lower()
    return any(h == a or h.endswith("." + a) for a in allowed_hosts)


@dataclass
class Fetched:
    path: Path
    sha256: str
    bytes: int
    url: str             # redacted


class _Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed):
        self.allowed = allowed

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not host_allowed(newurl, self.allowed):
            raise FetchError(f"redirect to disallowed destination {safe_url(newurl)}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str, dst: str | Path, *, deadline: Deadline | None = None, timeout_s: float | None = 120.0,
          max_bytes: int = DEFAULT_MAX_BYTES, allowed_hosts: tuple[str, ...] | None = DEFAULT_ALLOWED_HOSTS,
          expected_sha256: str | None = None, opener=None, clock=time.monotonic) -> Fetched:
    if not host_allowed(url, allowed_hosts):
        raise FetchError(f"download refused: {safe_url(url)} is not an allowed HTTPS destination")
    budget = deadline.clip(timeout_s) if deadline is not None else timeout_s
    if budget is None or budget <= 0.05:
        raise DeadlineExceeded("download", 0.05, budget or 0.0)
    end = clock() + budget
    opener = opener or urllib.request.build_opener(_Redirects(allowed_hosts))
    tmp = temp_beside(dst)
    h, n = hashlib.sha256(), 0
    try:
        try:
            resp = opener.open(url, timeout=max(0.05, min(30.0, end - clock())))
        except urllib.error.HTTPError as e:
            cls = TransientFetchError if e.code in (408, 425, 429, 500, 502, 503, 504) else FetchError
            e.close()
            raise cls(f"download HTTP {e.code} for {safe_url(url)}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            # Certificate verification and malformed TLS are not transient.
            import ssl
            reason = getattr(e, "reason", e)
            cls = FetchError if isinstance(reason, ssl.SSLError) else TransientFetchError
            raise cls(f"download failed for {safe_url(url)}: {type(e).__name__}") from None
        except OSError as e:
            raise FetchError(f"download failed for {safe_url(url)}: {type(e).__name__}") from None
        with resp:
            declared = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError(f"download refused: declared {declared} bytes > limit {max_bytes}")
            final = getattr(resp, "geturl", lambda: url)()
            if not host_allowed(final, allowed_hosts):
                raise FetchError(f"download ended at disallowed destination {safe_url(final)}")
            with open(tmp, "wb") as f:
                while True:
                    if clock() >= end:
                        raise FetchError(f"download of {safe_url(url)} exceeded its {budget:.1f}s allowance")
                    try:
                        block = resp.read(256 * 1024)
                    except (TimeoutError, ConnectionError, http.client.IncompleteRead) as e:
                        raise TransientFetchError(f"interrupted download: {type(e).__name__}") from None
                    if not block:
                        break
                    n += len(block)
                    if n > max_bytes:
                        raise FetchError(f"download exceeded the {max_bytes}-byte limit")
                    h.update(block)
                    f.write(block)
        if declared and declared.isdigit() and n != int(declared):
            raise TransientFetchError("downloaded byte count differs from Content-Length")
        if clock() >= end:
            raise FetchError("download deadline reached before publication")
        if deadline is not None:
            deadline.admit("download.publish", min_s=0)
        digest = h.hexdigest()
        if expected_sha256 and digest != expected_sha256:
            raise FetchError("downloaded bytes do not match the expected sha256")
        out = publish(tmp, dst)
        return Fetched(path=out, sha256=digest, bytes=n, url=safe_url(url))
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
