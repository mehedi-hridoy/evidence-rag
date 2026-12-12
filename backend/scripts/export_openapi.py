"""Print the FastAPI OpenAPI schema as JSON (no server, no database needed).

Used by ``npm run gen:api`` in web/ to generate the frontend types.
"""

import json
import sys

from evidencerag.interfaces.api.app import create_app


def main() -> None:
    # Lifespan (pool, embedder) is not started: only the route table is read.
    json.dump(create_app().openapi(), sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
