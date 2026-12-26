"""Write an OpenAPI document to standard output: `python -m app.export_openapi` (ADR-0120).

With no argument it is the public API, which `mise run generate:contract` commits as
`contract/openapi.json`; with `operator` it is the operators' API, committed as
`contract/openapi-operator.json`. The clients are generated from those files, never from a running
backend. A document comes from the imported application, so no database, service or production
setting is needed, and the keys are sorted so the same API always gives the same text.
"""

import json
import sys

from fastapi import FastAPI

from app import backoffice, main

APPLICATIONS = {"public": main.app, "operator": backoffice.app}


def schema_text(application: FastAPI) -> str:
    return json.dumps(application.openapi(), sort_keys=True, indent=2) + "\n"


if __name__ == "__main__":
    sys.stdout.write(schema_text(APPLICATIONS[sys.argv[1] if len(sys.argv) > 1 else "public"]))
