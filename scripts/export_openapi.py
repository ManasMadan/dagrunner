"""Write the API's OpenAPI document to `openapi.json`.

Run it with `make openapi`. The app it describes is built without a database or a broker, so
this needs neither. Keys are sorted so a change to the API shows as a small diff, and a test
fails when the committed file is out of date.
"""

import json
import sys
from collections.abc import Sequence
from pathlib import Path

from apps.api.app import document_app

DEFAULT_OUTPUT = Path("openapi.json")


def render() -> str:
    """Return the document as JSON text, with sorted keys and a final newline."""
    document: object = document_app().openapi()
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Write the document to the path given as the only argument, else `DEFAULT_OUTPUT`."""
    args = sys.argv[1:] if argv is None else argv
    output = Path(args[0]) if args else DEFAULT_OUTPUT
    output.write_text(render())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
