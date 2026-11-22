"""Run every test script; non-zero exit if any fails."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
tests = sorted(f for f in os.listdir(HERE) if f.startswith("test_") and f.endswith(".py"))
failed = []
for t in tests:
    print(f"=== {t}", flush=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, t)], cwd=ROOT,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    if r.returncode:
        failed.append(t)
print("\nFAILED: " + ", ".join(failed) if failed else "\nALL TESTS PASSED")
sys.exit(1 if failed else 0)
