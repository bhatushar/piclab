from __future__ import annotations

import piclab


def test_package_imports() -> None:
    assert callable(piclab.main)
