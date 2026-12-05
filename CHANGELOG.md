# Changelog

## 0.1.0 - 2026-12-05

First release.

- `dupfind scan` groups duplicate files by size then SHA-256 content hash.
- `--min-size`, `--exclude`, `--follow-symlinks`, `--count-hardlinks`, `--json`.
- `dupfind prune` plans a move of extra copies into a trash folder, `--apply` to do it.
- Hard links to the same inode are counted once unless asked for.
