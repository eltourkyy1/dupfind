"""Command line interface for dupfind."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from . import __version__
from .scanner import (
    DupfindError,
    PruneAction,
    ScanResult,
    apply_prune,
    plan_prune,
    scan,
)

EXIT_OK = 0
EXIT_DUPLICATES = 1
EXIT_ERROR = 2


def human_bytes(size: float) -> str:
    """Format a byte count with a short unit suffix."""
    units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"]
    value = float(size)
    for unit in units:
        if abs(value) < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{int(size)} B"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dupfind",
        description="Find duplicate files by content hash, and optionally move the extra copies to a trash folder.",
    )
    parser.add_argument("--version", action="version", version=f"dupfind {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("paths", nargs="+", metavar="PATH", help="file or directory to scan")
    common.add_argument("--min-size", type=int, default=1, metavar="BYTES", help="ignore files smaller than this (default: 1)")
    common.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="skip names or paths matching this glob (repeatable)")
    common.add_argument("--follow-symlinks", action="store_true", help="follow symbolic links while walking")
    common.add_argument("--count-hardlinks", action="store_true", help="treat hard links to the same inode as separate files")
    common.add_argument("--json", action="store_true", help="print machine-readable JSON")

    scan_parser = subparsers.add_parser("scan", parents=[common], help="list groups of duplicate files")
    scan_parser.set_defaults(func=cmd_scan)

    prune_parser = subparsers.add_parser("prune", parents=[common], help="move duplicate files into a trash folder")
    prune_parser.add_argument("--trash", required=True, metavar="DIR", help="folder that receives the duplicates")
    prune_parser.add_argument("--keep", choices=["first", "oldest", "newest"], default="first", help="which copy to keep (default: first)")
    prune_parser.add_argument("--apply", action="store_true", help="actually move files; without it prune only reports")
    prune_parser.set_defaults(func=cmd_prune)
    return parser


def _scan_from_args(args: argparse.Namespace) -> ScanResult:
    return scan(
        args.paths,
        exclude=args.exclude,
        min_size=args.min_size,
        follow_symlinks=args.follow_symlinks,
        count_hardlinks=args.count_hardlinks,
    )


def cmd_scan(args: argparse.Namespace) -> int:
    result = _scan_from_args(args)
    if args.json:
        print(json.dumps(_result_payload(result), indent=2))
    else:
        if not result.groups:
            print(f"No duplicates found in {result.files_scanned} files ({human_bytes(result.bytes_scanned)} scanned).")
        for group in result.groups:
            print(f"{human_bytes(group.size)} x {len(group.files)} copies (sha256 {group.digest[:12]})")
            for entry in group.files:
                print(f"  {entry.path}")
            print()
        if result.groups:
            print(
                f"{len(result.groups)} duplicate groups, {result.duplicate_files} extra files, "
                f"{human_bytes(result.wasted_bytes)} reclaimable out of {result.files_scanned} files scanned."
            )
    _print_errors(result.errors)
    return EXIT_DUPLICATES if result.groups else EXIT_OK


def cmd_prune(args: argparse.Namespace) -> int:
    result = _scan_from_args(args)
    actions = plan_prune(result.groups, trash_dir=args.trash, keep=args.keep)
    moved: list[PruneAction] = []
    errors = list(result.errors)
    if args.apply and actions:
        moved = apply_prune(actions, on_error=errors.append)
    planned = actions if args.apply else actions
    if args.json:
        print(
            json.dumps(
                {
                    **_result_payload(result),
                    "applied": bool(args.apply),
                    "trash": str(Path(args.trash)),
                    "planned": [_action_payload(action) for action in planned],
                    "moved": [_action_payload(action) for action in moved],
                    "errors": errors,
                },
                indent=2,
            )
        )
    else:
        if not planned:
            print("Nothing to prune: no duplicates found.")
        for action in planned:
            verb = "moved" if args.apply and action in moved else "would move"
            print(f"{verb} {action.path} -> {action.destination} (keeping {action.kept})")
        if planned:
            total = sum(action.size for action in planned)
            if args.apply:
                print(f"Moved {len(moved)} files ({human_bytes(total)}) into {args.trash}. Nothing was deleted.")
            else:
                print(f"Dry run: {len(planned)} files ({human_bytes(total)}) would move into {args.trash}. Re-run with --apply.")
    _print_errors(errors)
    if errors:
        return EXIT_ERROR
    return EXIT_DUPLICATES if planned else EXIT_OK


def _result_payload(result: ScanResult) -> dict:
    return {
        "files_scanned": result.files_scanned,
        "bytes_scanned": result.bytes_scanned,
        "duplicate_groups": len(result.groups),
        "duplicate_files": result.duplicate_files,
        "wasted_bytes": result.wasted_bytes,
        "groups": [
            {
                "sha256": group.digest,
                "size": group.size,
                "wasted_bytes": group.wasted_bytes,
                "files": [str(entry.path) for entry in group.files],
            }
            for group in result.groups
        ],
        "errors": result.errors,
    }


def _action_payload(action: PruneAction) -> dict:
    return {
        "path": str(action.path),
        "kept": str(action.kept),
        "size": action.size,
        "destination": str(action.destination),
    }


def _print_errors(errors: Sequence[str]) -> None:
    for message in errors:
        print(f"warning: {message}", file=sys.stderr)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except DupfindError as exc:
        print(f"dupfind: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("dupfind: interrupted", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
