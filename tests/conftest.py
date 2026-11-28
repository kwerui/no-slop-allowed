import os

# Core tests must not depend on the GX10 being reachable: point textcheck at a closed port.
# test_textcheck.py restores the real URL for its live test.
REAL_GX10 = os.environ.get("GX10_URL", "http://192.168.4.75:9000")
os.environ["GX10_URL"] = "http://127.0.0.1:9"
