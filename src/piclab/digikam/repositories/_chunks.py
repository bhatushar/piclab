"""Chunk id lists to stay below SQLite parameter limits."""

from __future__ import annotations

from collections.abc import Iterable, Iterator


def chunked[T](values: Iterable[T], size: int) -> Iterator[list[T]]:
    """Yield lists of at most ``size`` values.

    SQLite builds have a limit on the number of bound parameters. Repositories
    use this helper for ``IN`` queries with caller-supplied id lists.

    Args:
        values: Values to split into chunks.
        size: Maximum chunk length.

    Yields:
        Non-empty lists of at most ``size`` values.

    Raises:
        ValueError: If ``size`` is not positive.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    chunk: list[T] = []
    for value in values:
        chunk.append(value)
        if len(chunk) >= size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk
