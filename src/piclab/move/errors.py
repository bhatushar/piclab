"""Error hierarchy for the ``piclab move`` command."""

from __future__ import annotations

from piclab.errors import PicLabError


class MoveError(PicLabError):
    """Base class for move command failures."""


class ActiveJournalError(MoveError):
    """An interrupted or concurrent run already owns the destination."""


class LockError(MoveError):
    """Another process holds the recovery lock."""


class DestinationConflictError(MoveError):
    """A destination path appeared or did not match the recorded action."""


class SourceChangedError(MoveError):
    """A source entry disappeared or changed after planning."""


class SourceUnavailableError(MoveError):
    """The source root or one of its files cannot be read."""


class IntegrityError(MoveError):
    """A copy, move, or recovery step failed verification."""


class JournalError(MoveError):
    """The move journal is missing, invalid, or incompatible."""


class ExecutionError(MoveError):
    """Applying or reverting a move failed."""


class CrossDeviceError(MoveError):
    """A rename crossed filesystem boundaries unexpectedly."""
