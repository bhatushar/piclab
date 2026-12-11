from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from .factories import OrganizerFixture


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "workspace"
    root.mkdir()
    return root


@pytest.fixture
def organizer(tmp_path: Path, workspace: Path) -> Iterator[OrganizerFixture]:
    fixture = OrganizerFixture.create(tmp_path, workspace)
    try:
        yield fixture
    finally:
        fixture.close()
