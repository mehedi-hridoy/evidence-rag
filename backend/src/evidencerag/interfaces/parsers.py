"""The document-parser registry shared by the API and the CLI.

Keyed by lowercase suffix, e.g. ".md". Read ``PARSERS`` at call time, not import time.
"""

from collections.abc import Mapping

from evidencerag.adapters.parsers.markdown import parse as parse_markdown
from evidencerag.domain.document import Parser

PARSERS: Mapping[str, Parser] = {".md": parse_markdown}
