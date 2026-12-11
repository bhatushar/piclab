"""piclab package entry point."""

from .cli import main as _main


def main() -> int:
    """Run the piclab command-line entry point."""
    return _main()
