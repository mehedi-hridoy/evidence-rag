"""NumPy exact cosine top-k: the ground truth pgvector must match (PRD ADR-004, RET-1).

Pure and I/O-free. This module is core logic written by the user; it is a scaffold.
"""

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True, slots=True)
class VectorHit:
    """One search result.

    ``index`` is the row position in the input matrix (the adapter maps it to a chunk id
    through its own ordered list). ``rank`` is the 1-based position in the result list
    RRF uses 1/(k+rank)).
    ``score`` is cosine similarity.
    """

    index: int
    rank: int
    score: float


def exact_cosine_top_k(
    query: npt.NDArray[np.float32],
    matrix: npt.NDArray[np.float32],
    k: int,
) -> list[VectorHit]:
    """Return the top-``k`` rows of ``matrix`` by cosine similarity to ``query``.

    Contract:
    - ``query`` has shape ``(d,)``; ``matrix`` has shape ``(n, d)``;
      float32 expected, not checked. Inputs are upcast to float64 before norms and dot
      products.
    - Inputs need not be normalised; the function normalises. Any zero-norm row or a
      zero-norm query raises ``ValueError``.
    - ``score`` is the cosine similarity as a Python ``float``.
    - Order: score descending, then row index ascending (deterministic tie-break).
    - ``rank`` is 1..len(result) in that order; ``index`` is the matrix row.
    - ``k > n`` returns all ``n`` hits; ``n == 0`` returns ``[]``.
    - ``k <= 0`` raises ``ValueError``; ``query.shape[0] != matrix.shape[1]`` raises
      ``ValueError``.
    """
    raise NotImplementedError
