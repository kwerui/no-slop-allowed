import os

# Core tests must not depend on the GX10 being reachable: point textcheck at a closed port.
# test_textcheck.py restores the real URL for its live test.
REAL_GX10 = os.environ.get("GX10_URL", "")
os.environ["GX10_URL"] = "http://127.0.0.1:9"

# ...and must not spend fal credit: live fal tests opt in with SLON_LIVE_FAL=1.
REAL_FAL_KEY = os.environ.pop("FAL_KEY", None)

# Hermetic run configuration (Section 7 audit, A-NEW-010): a developer shell's SLON_* settings (deadline epoch,
# paid/upload authorization, spending caps, planning model ...) must not change test outcomes. Tests that need
# one set it with monkeypatch. SLON_LIVE_FAL stays: it is the explicit live opt-in read by test_textcheck.py.
CLEARED_RUN_ENV = {k: os.environ.pop(k) for k in [k for k in os.environ if k.startswith("SLON_")]
                   if k != "SLON_LIVE_FAL"}
