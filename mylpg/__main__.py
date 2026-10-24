import json
import sys

from .fetch import refresh, status

if len(sys.argv) != 2 or sys.argv[1] not in ("refresh", "status"):
    raise SystemExit("Usage: python -m mylpg refresh|status")
print(json.dumps(refresh() if sys.argv[1] == "refresh" else status(), ensure_ascii=False, indent=2))
