"""dupfind - find duplicate files by content hash."""

__version__ = "0.1.0"

from .scanner import (  # noqa: F401
    DuplicateGroup,
    DupfindError,
    FileEntry,
    PruneAction,
    ScanResult,
    apply_prune,
    find_duplicates,
    hash_file,
    plan_prune,
    scan,
)

__all__ = [
    "DuplicateGroup",
    "DupfindError",
    "FileEntry",
    "PruneAction",
    "ScanResult",
    "apply_prune",
    "find_duplicates",
    "hash_file",
    "plan_prune",
    "scan",
    "__version__",
]
