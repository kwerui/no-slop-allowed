"""UNFLAT / AI Slon rendering pipeline (P0).

storyboard.json + assets.json -> timeline.json -> final MP4 + render.json

The renderer only depends on the JSON contracts documented in rendering/README.md,
never on the internals of creative/, semantic/, vision/ or core/agent/.
"""

__version__ = "0.1.0"
SCHEMA_VERSION = "0.1"
