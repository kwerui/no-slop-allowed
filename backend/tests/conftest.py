"""Hermetic run configuration for the Backend tests (Section 7 audit, A-NEW-010): a developer shell's SLON_*
settings (deadline epoch, paid/upload authorization, spending caps ...) must not change test outcomes.
Same rule as tests/conftest.py; SLON_LIVE_FAL stays as the explicit live opt-in."""
import os

CLEARED_RUN_ENV = {k: os.environ.pop(k) for k in [k for k in os.environ if k.startswith("SLON_")]
                   if k != "SLON_LIVE_FAL"}
