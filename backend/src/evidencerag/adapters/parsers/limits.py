"""What runs inside the parse worker process: a memory ceiling around one parser call.

A PDF's streams are compressed, so a small file can expand to gigabytes. The ceiling turns that
into an error in the worker instead of memory pressure on the host.
"""

import resource

from evidencerag.domain.document import ParsedDocument, Parser, ParseRejected


def parse_within(parser: Parser, data: bytes, memory_bytes: int) -> ParsedDocument:
    """Call ``parser(data)`` with this process's data segment capped (Linux counts mmap too).

    Only for a worker process: the limit stays on the process that calls it.
    """
    _, hard = resource.getrlimit(resource.RLIMIT_DATA)
    soft = memory_bytes if hard == resource.RLIM_INFINITY else min(memory_bytes, hard)
    resource.setrlimit(resource.RLIMIT_DATA, (soft, hard))
    try:
        return parser(data)
    except ParseRejected as exc:
        # A parser that wraps every failure hides the MemoryError behind a vaguer message.
        if isinstance(exc.__cause__, MemoryError):
            raise ParseRejected("file needs too much memory to read") from None
        raise
    except MemoryError:
        raise ParseRejected("file needs too much memory to read") from None
