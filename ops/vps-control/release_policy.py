"""Pure release admission checks; caller must obtain evidence from trusted Git/CI."""
import re
from pathlib import PurePosixPath

SHA = re.compile(r"[0-9a-f]{40}")
ALLOWED = ("backend/value_screener/bt05_", "backend/tests/test_bt05_")

def validate_release(revision, ci_revision, ci_conclusion, changes):
    if not isinstance(revision, str) or not SHA.fullmatch(revision):
        raise ValueError("Invalid release revision")
    if ci_revision != revision or ci_conclusion != "success":
        raise ValueError("CI evidence does not match release")
    if not isinstance(changes, (list, tuple)) or not changes:
        raise ValueError("Missing change evidence")
    seen = set()
    for path, mode, status in changes:
        if not isinstance(path, str):
            raise ValueError("Invalid path")
        p = PurePosixPath(path)
        if (p.is_absolute() or str(p) != path or ".." in p.parts
                or not path.startswith(ALLOWED) or p.suffix != ".py"
                or len(p.parts) != 3 or mode != "100644"
                or status not in ("A", "M") or path in seen):
            raise ValueError("Disallowed release change")
        seen.add(path)
    return revision
