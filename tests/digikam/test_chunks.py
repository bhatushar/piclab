from __future__ import annotations

import pytest

from piclab.digikam.repositories._chunks import chunked


def test_chunked_splits_values() -> None:
    assert list(chunked([1, 2, 3, 4, 5], 2)) == [[1, 2], [3, 4], [5]]


def test_chunked_handles_empty_input() -> None:
    empty: list[int] = []
    assert list(chunked(empty, 3)) == []


def test_chunked_rejects_non_positive_size() -> None:
    with pytest.raises(ValueError, match="positive"):
        list(chunked([1], 0))
