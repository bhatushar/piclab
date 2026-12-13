"""Verified filesystem primitives used by the move executor.

Every mutation the command performs goes through this module. Copies are
written to a temporary file, fsynced, verified, and only then renamed into
place, so a final filename never holds partially written bytes.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import tempfile
from pathlib import Path
from typing import Final

from .errors import CrossDeviceError, ExecutionError, IntegrityError, SourceUnavailableError
from .models import VerifyMode

CHUNK_SIZE: Final[int] = 1024 * 1024
"""Read size used when hashing and copying files."""

TEMP_SUFFIX: Final[str] = ".piclab-tmp"
"""Suffix used for temporary copies."""


def device_of(path: Path) -> int:
    """Return the filesystem device identifier for a path.

    Args:
        path: Existing path to inspect.

    Returns:
        The ``st_dev`` value for the path.
    """
    return path.stat().st_dev


def exists(path: Path) -> bool:
    """Return whether a path exists without following symlinks."""
    return os.path.lexists(path)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file.

    Args:
        path: File to hash.

    Returns:
        Lowercase hexadecimal digest.
    """
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(CHUNK_SIZE):
                digest.update(chunk)
    except OSError as error:
        raise IntegrityError(f"Cannot read {path} for verification: {error}") from error
    return digest.hexdigest()


def copy_verified_to(
    directory: Path,
    source: Path,
    *,
    expected_size: int,
    verify: VerifyMode,
    name_hint: str,
) -> tuple[Path, str]:
    """Copy a file to a verified temporary file in ``directory``.

    The temporary file is fsynced and checked against the expected size. In
    ``hash`` mode it is also re-read and compared with the digest computed while
    copying.

    Args:
        directory: Directory that receives the temporary file.
        source: Source file to copy.
        expected_size: Size recorded during planning.
        verify: Verification mode.
        name_hint: Prefix used for the temporary file name.

    Returns:
        The temporary path and the SHA-256 digest of the copied bytes.

    Raises:
        ExecutionError: If the destination cannot be written.
        IntegrityError: If the copy does not match the expected size or digest.
        SourceUnavailableError: If the source cannot be read.
    """
    try:
        directory.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(
            prefix=f".{name_hint}.",
            suffix=TEMP_SUFFIX,
            dir=directory,
        )
    except OSError as error:
        raise ExecutionError(f"Cannot create a temporary file in {directory}: {error}") from error

    temp = Path(name)
    digest = hashlib.sha256()
    written = 0
    try:
        with os.fdopen(descriptor, "wb") as target:
            descriptor = -1
            try:
                with source.open("rb") as handle:
                    while chunk := handle.read(CHUNK_SIZE):
                        digest.update(chunk)
                        written += len(chunk)
                        try:
                            _ = target.write(chunk)
                        except OSError as error:
                            raise ExecutionError(f"Cannot write {temp}: {error}") from error
            except OSError as error:
                raise SourceUnavailableError(f"Cannot read {source}: {error}") from error
            target.flush()
            try:
                os.fsync(target.fileno())
            except OSError as error:
                raise ExecutionError(f"Cannot fsync {temp}: {error}") from error

        if written != expected_size:
            raise IntegrityError(
                f"Copied file has the wrong size: {source} ({expected_size} -> {written})"
            )
        expected_hash = digest.hexdigest()
        if verify is VerifyMode.HASH and sha256_file(temp) != expected_hash:
            raise IntegrityError(f"Copied file failed SHA-256 verification: {temp}")
        return temp, expected_hash
    except BaseException:
        temp.unlink(missing_ok=True)
        raise
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def apply_metadata(
    destination: Path,
    *,
    mode: int,
    mtime_ns: int,
    is_symlink: bool = False,
) -> None:
    """Apply recorded permission bits and modification time.

    Args:
        destination: Path whose metadata is updated.
        mode: Recorded ``lstat`` mode bits.
        mtime_ns: Recorded modification time in nanoseconds.
        is_symlink: Skip ``chmod`` and do not follow the link.

    Raises:
        ExecutionError: If the metadata cannot be applied.
    """
    try:
        if not is_symlink:
            os.chmod(destination, stat.S_IMODE(mode))
        os.utime(
            destination,
            ns=(mtime_ns, mtime_ns),
            follow_symlinks=not is_symlink,
        )
    except (OSError, NotImplementedError) as error:
        raise ExecutionError(f"Cannot apply metadata to {destination}: {error}") from error


def copy_extended_attributes(
    source: Path,
    destination: Path,
    *,
    is_symlink: bool = False,
) -> tuple[str, ...]:
    """Copy extended attributes and return non-fatal warnings.

    macOS resource forks and Finder tags are extended attributes, so this is
    best-effort by design: a destination filesystem such as exFAT may reject
    them, and the move should not fail solely because metadata is unsupported.

    Args:
        source: Path to read attributes from.
        destination: Path to write attributes to.
        is_symlink: Read attributes from the link itself.

    Returns:
        One warning per attribute or namespace that could not be copied.
    """
    if not hasattr(os, "listxattr") or not hasattr(os, "setxattr"):
        return ()
    try:
        names = os.listxattr(source, follow_symlinks=not is_symlink)
    except OSError as error:
        return (f"Cannot read extended attributes on {source}: {error}",)

    warnings: list[str] = []
    for name in names:
        try:
            value = os.getxattr(source, name, follow_symlinks=not is_symlink)
            os.setxattr(destination, name, value, follow_symlinks=not is_symlink)
        except OSError as error:
            warnings.append(f"Cannot copy extended attribute {name!r} to {destination}: {error}")
    return tuple(dict.fromkeys(warnings))


def move_replace(source: Path, destination: Path) -> None:
    """Rename a path atomically, refusing to cross filesystems.

    Args:
        source: Existing path to rename.
        destination: Target path. Must not exist.

    Raises:
        CrossDeviceError: If the rename crosses filesystem boundaries.
        ExecutionError: If the rename fails.
    """
    try:
        os.replace(source, destination)
    except OSError as error:
        if error.errno == errno.EXDEV:
            raise CrossDeviceError(
                f"Rename crossed filesystem boundaries: {source} -> {destination}"
            ) from error
        raise ExecutionError(f"Cannot move {source} to {destination}: {error}") from error


def fsync_directory(directory: Path) -> None:
    """Best-effort fsync of a directory after a rename."""
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def remove_directory(path: Path) -> None:
    """Remove a tool-owned directory tree.

    Args:
        path: Tool-owned directory such as the staging area.

    Raises:
        ExecutionError: If removal fails.
    """
    import shutil

    if not path.exists():
        return
    try:
        shutil.rmtree(path)
    except OSError as error:
        raise ExecutionError(f"Cannot remove {path}: {error}") from error


def identity_matches(path: Path, *, device: int, inode: int, size: int) -> bool:
    """Return whether a path is the same inode as a recorded entry."""
    try:
        current = path.lstat()
    except OSError:
        return False
    return current.st_dev == device and current.st_ino == inode and current.st_size == size
