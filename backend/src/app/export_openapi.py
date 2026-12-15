"""Write the OpenAPI document to standard output: `python -m app.export_openapi` (ADR-0120).

`mise run generate:contract` commits this output as `contract/openapi.json`, and the frontend's
client is generated from that file, never from a running backend. The document comes from the
imported application, so no database, service or production setting is needed, and the keys are
sorted so the same API always gives the same text.
"""

import json
import sys

from app.main import app


def schema_text() -> str:
    return json.dumps(app.openapi(), sort_keys=True, indent=2) + "\n"


if __name__ == "__main__":
    sys.stdout.write(schema_text())
