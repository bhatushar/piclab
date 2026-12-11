"""Error hierarchy for the media organizer."""

from piclab.errors import PicLabError


class OrganizeError(PicLabError):
    """Base class for media organizer failures."""


class UnsupportedSourceError(OrganizeError):
    """The workspace or one of its sources cannot be organized."""


class MetadataNotFoundError(OrganizeError):
    """Required metadata is absent from the digiKam database."""


class AmbiguousMetadataError(OrganizeError):
    """Members or tags disagree in a way that requires a decision."""


class LabelConflictError(OrganizeError):
    """A label cannot be chosen unambiguously."""


class MissingFinalExportError(OrganizeError):
    """A collection unit has no usable final export."""


class DestinationConflictError(OrganizeError):
    """A destination name is already occupied or cannot be allocated."""


class WithinUnitCollisionError(OrganizeError):
    """Two members of one unit have the same role and extension."""


class InteractionRequiredError(OrganizeError):
    """A decision is required but interactive prompting is unavailable."""


class RunCancelledError(OrganizeError):
    """The user chose to terminate a unit at an interactive prompt."""


class IntegrityError(OrganizeError):
    """A copy or move failed verification."""


class JournalError(OrganizeError):
    """The resume journal is missing, invalid, or incompatible."""


class CrossDeviceMoveError(OrganizeError):
    """A move crossed filesystem boundaries."""


class ExecutionError(OrganizeError):
    """Applying the plan failed."""
