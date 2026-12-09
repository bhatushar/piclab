"""Shared exceptions for all piclab tools."""


class PicLabError(Exception):
    """Base class for all piclab errors."""


class ConfigError(PicLabError):
    """Configuration is missing, unreadable, or invalid."""
