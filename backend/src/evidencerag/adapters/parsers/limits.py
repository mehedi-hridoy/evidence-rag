"""What runs inside the parse worker process: a memory ceiling around one parser call.

A PDF's streams are compressed, so a small file can expand to gigabytes. The ceiling turns that
into an error in the worker instead of memory pressure on the host.
"""

import ctypes
import resource
import signal
import sys

from evidencerag.domain.document import ParsedDocument, Parser, ParseRejected

_PR_SET_PDEATHSIG = 1
_TOO_BIG = "file needs too much memory to read"


def parse_within(parser: Parser, data: bytes, memory_bytes: int) -> ParsedDocument:
    """Call ``parser(data)`` with this process's data segment capped (Linux counts mmap too).

    Only for a worker process: the limit stays on the process, and the process is set to die
    with its parent, so a killed server leaves no reader running.
    """
    if sys.platform == "linux":
        ctypes.CDLL(None).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL)
    _, hard = resource.getrlimit(resource.RLIMIT_DATA)
    soft = memory_bytes if hard == resource.RLIM_INFINITY else min(memory_bytes, hard)
    resource.setrlimit(resource.RLIMIT_DATA, (soft, hard))
    try:
        return parser(data)
    except Exception as exc:
        if not _out_of_memory(exc):
            raise
    # Raised outside the handler, so the traceback that holds the large objects is gone first.
    raise ParseRejected(_TOO_BIG)


def _out_of_memory(exc: BaseException | None) -> bool:
    """A MemoryError anywhere behind ``exc``: parsers and pdfplumber wrap it more than once."""
    seen: set[int] = set()
    todo = [exc]
    while todo:
        current = todo.pop()
        if current is None or id(current) in seen:
            continue
        if isinstance(current, MemoryError):
            return True
        seen.add(id(current))
        todo += [current.__cause__, current.__context__]
        todo += [arg for arg in current.args if isinstance(arg, BaseException)]
    return False
