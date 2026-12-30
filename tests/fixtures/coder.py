"""Stand-in for an external coding model in the tests."""

import json

print(
    "AGORA_RESULT "
    + json.dumps({"rows": [], "count": 0, "note": "written by an external coder"})
)
