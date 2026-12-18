"""Run one guarded synthetic lifecycle from a source checkout, never from HAOS."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
CASE = "test_d66_c64_offline_return_interrupted_import_and_lost_ack"


def main():
    if len(sys.argv) != 1:
        print("Usage: python scripts/rehearse_ltm2_guarded_sync.py", file=sys.stderr)
        return 2
    sys.path[:0] = [str(ROOT), str(ROOT / "tests" / "integration")]
    from test_portal_d21_durable_sync import DurableAssignmentTests

    case = DurableAssignmentTests(CASE)
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([case]))
    # A skip or missing summary is not a successful rehearsal.
    summary = getattr(case, "rehearsal_summary", None)
    if not result.wasSuccessful() or result.skipped or summary is None:
        return 1
    print(json.dumps({"mode": "fixture-only", **summary}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
