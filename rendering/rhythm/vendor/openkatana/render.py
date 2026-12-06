"""Import shim: only `write_json`, copied verbatim from openkatana/render.py@b9282bf (lines 27-31).

reference_measure.py imports `from .render import write_json`; the rest of upstream render.py is a
Chromium/Playwright renderer that UNFLAT does not use, so it is intentionally not vendored.
"""
import json
from pathlib import Path


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    temp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding='utf-8')
    temp.replace(path)
