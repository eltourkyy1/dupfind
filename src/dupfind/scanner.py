"""Core scanning logic for dupfind: find duplicate files by content hash.

Everything here uses only the Python standard library. Files are grouped by
size first, so only files that could possibly be identical are ever read in
full.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from dataclasses import dataclass, field
from fnmatch import fnmatch
from pathlib import Path
from typing import Callable, Iterable, Iterator, Sequence

CHUNK_SIZE = 1024 * 1024  # 1 MiB

ErrorHandler = Callable[[str], None]


class DupfindError(Exception):
    """A problem the user can fix, such as a missing path."""


@dataclass(frozen=True)
class FileEntry:
    """One regular file seen during a scan."""

    path: Path
    size: int
    mtime: float
    device: int
    inode: int

    @property
    def identity(self) -> tuple[int, int]:
        """(device, inode) pair used to spot hard links to the same file."""
        return (self.device, self.inode)


@dataclass
class DuplicateGroup:
    """Files that share the same content hash."""

    digest: str
    size: int
    files: list[FileEntry] = field(default_factory=list)

    @property
    def wasted_bytes(self) -> int:
        """Bytes that could be freed by keeping a single copy."""
        return self.size * max(len(self.files) - 1, 0)


@dataclass
class ScanResult:
    groups: list[DuplicateGroup]
    files_scanned: int
    bytes_scanned: int
    errors: list[str] = field(default_factory=list)

    @property
    def duplicate_files(self) -> int:
        return sum(len(group.files) - 1 for group in self.groups)

    @property
    def wasted_bytes(self) -> int:
        return sum(group.wasted_bytes for group in self.groups)


def hash_file(path: Path, chunk_size: int = CHUNK_SIZE) -> str:
    """Return the SHA-256 hex digest of a file, read in fixed-size chunks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches_exclude(path: Path, root: Path, patterns: Sequence[str]) -> bool:
    if not patterns:
        return False
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        relative = path.as_posix()
    for pattern in patterns:
        if fnmatch(path.name, pattern) or fnmatch(relative, pattern):
            return True
        # A pattern like "build" should also drop the directory itself.
        if fnmatch(relative + "/", pattern.rstrip("/") + "/"):
            return True
    return False


def iter_files(
    roots: Iterable[Path | str],
    *,
    exclude: Sequence[str] = (),
    min_size: int = 1,
    follow_symlinks: bool = False,
    on_error: ErrorHandler | None = None,
) -> Iterator[FileEntry]:
    """Yield a FileEntry for every regular file under each root.

    Directories are walked in sorted order so runs are reproducible. Symlinked
    files are skipped unless follow_symlinks is set; broken or unreadable
    entries are reported through on_error and otherwise ignored.
    """
    for raw_root in roots:
        root = Path(raw_root)
        if not root.exists():
            raise DupfindError(f"path does not exist: {root}")
        if root.is_file() or (follow_symlinks and root.is_symlink()):
            entry = _make_entry(root, on_error)
            if entry is not None and entry.size >= min_size:
                if not _matches_exclude(entry.path, root.parent, exclude):
                    yield entry
            continue
        if not root.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_symlinks):
            base = Path(dirpath)
            dirnames[:] = sorted(
                name
                for name in dirnames
                if not _matches_exclude(base / name, root, exclude)
                and (follow_symlinks or not (base / name).is_symlink())
            )
            for name in sorted(filenames):
                path = base / name
                if _matches_exclude(path, root, exclude):
                    continue
                if path.is_symlink() and not follow_symlinks:
                    continue
                entry = _make_entry(path, on_error)
                if entry is not None and entry.size >= min_size:
                    yield entry


def _make_entry(path: Path, on_error: ErrorHandler | None) -> FileEntry | None:
    try:
        stat = path.stat()
    except OSError as exc:
        if on_error is not None:
            on_error(f"cannot stat {path}: {exc}")
        return None
    return FileEntry(path=path, size=stat.st_size, mtime=stat.st_mtime, device=stat.st_dev, inode=stat.st_ino)


def find_duplicates(
    entries: Iterable[FileEntry],
    *,
    chunk_size: int = CHUNK_SIZE,
    on_error: ErrorHandler | None = None,
) -> list[DuplicateGroup]:
    """Group entries whose content is byte-identical.

    Files are bucketed by size first, so a directory of mostly unique files is
    hashed only where a collision is possible.
    """
    by_size: dict[int, list[FileEntry]] = {}
    for entry in entries:
        by_size.setdefault(entry.size, []).append(entry)

    groups: list[DuplicateGroup] = []
    for size in sorted(by_size):
        bucket = by_size[size]
        if len(bucket) < 2:
            continue
        by_digest: dict[str, DuplicateGroup] = {}
        for entry in bucket:
            try:
                digest = hash_file(entry.path, chunk_size)
            except OSError as exc:
                if on_error is not None:
                    on_error(f"cannot read {entry.path}: {exc}")
                continue
            group = by_digest.get(digest)
            if group is None:
                by_digest[digest] = DuplicateGroup(digest=digest, size=size, files=[entry])
            else:
                group.files.append(entry)
        groups.extend(group for group in by_digest.values() if len(group.files) > 1)

    for group in groups:
        group.files.sort(key=lambda entry: entry.path.as_posix())
    groups.sort(key=lambda group: (-group.wasted_bytes, group.digest))
    return groups


def scan(
    roots: Iterable[Path | str],
    *,
    exclude: Sequence[str] = (),
    min_size: int = 1,
    follow_symlinks: bool = False,
    count_hardlinks: bool = False,
    chunk_size: int = CHUNK_SIZE,
) -> ScanResult:
    """Scan roots and return every group of duplicate files."""
    errors: list[str] = []
    collected: list[FileEntry] = []
    seen_inodes: set[tuple[int, int]] = set()
    for entry in iter_files(
        roots,
        exclude=exclude,
        min_size=min_size,
        follow_symlinks=follow_symlinks,
        on_error=errors.append,
    ):
        if not count_hardlinks:
            if entry.identity in seen_inodes:
                continue
            seen_inodes.add(entry.identity)
        collected.append(entry)

    groups = find_duplicates(collected, chunk_size=chunk_size, on_error=errors.append)
    return ScanResult(
        groups=groups,
        files_scanned=len(collected),
        bytes_scanned=sum(entry.size for entry in collected),
        errors=errors,
    )


@dataclass(frozen=True)
class PruneAction:
    """Move one duplicate file into the trash directory."""

    path: Path
    kept: Path
    size: int
    destination: Path


def plan_prune(
    groups: Iterable[DuplicateGroup],
    *,
    trash_dir: Path | str,
    keep: str = "first",
) -> list[PruneAction]:
    """Decide which file in each group to keep and where the rest should go.

    keep is one of "first" (alphabetical path order), "oldest" (earliest
    modification time) or "newest" (latest modification time).
    """
    if keep not in {"first", "oldest", "newest"}:
        raise DupfindError(f"unknown keep strategy: {keep}")
    trash = Path(trash_dir)
    actions: list[PruneAction] = []
    taken: set[Path] = set()
    for group in groups:
        if len(group.files) < 2:
            continue
        if keep == "first":
            keeper = group.files[0]
        elif keep == "oldest":
            keeper = min(group.files, key=lambda entry: (entry.mtime, entry.path.as_posix()))
        else:
            keeper = max(group.files, key=lambda entry: (entry.mtime, entry.path.as_posix()))
        for entry in group.files:
            if entry.path == keeper.path:
                continue
            destination = _unique_destination(trash, entry.path, taken)
            taken.add(destination)
            actions.append(PruneAction(path=entry.path, kept=keeper.path, size=entry.size, destination=destination))
    return actions


def _unique_destination(trash: Path, source: Path, taken: set[Path]) -> Path:
    candidate = trash / source.name
    counter = 1
    while candidate in taken or candidate.exists():
        candidate = trash / f"{source.stem}.{counter}{source.suffix}"
        counter += 1
    return candidate


def apply_prune(actions: Iterable[PruneAction], *, on_error: ErrorHandler | None = None) -> list[PruneAction]:
    """Move each planned file into the trash directory and return what moved."""
    moved: list[PruneAction] = []
    for action in actions:
        try:
            action.destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(action.path), str(action.destination))
        except OSError as exc:
            if on_error is not None:
                on_error(f"cannot move {action.path}: {exc}")
            continue
        moved.append(action)
    return moved
