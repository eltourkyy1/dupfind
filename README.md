# dupfind

A small command line tool that finds duplicate files by content and gets rid of the extra copies without deleting anything.

No dependencies. Python 3.9+ and the standard library.

```
$ dupfind scan ~/Downloads
4.2 MiB x 2 copies (sha256 1a2b3c4d5e6f)
  /home/me/Downloads/scan-report.pdf
  /home/me/Downloads/copy/scan-report.pdf

1 duplicate group, 1 extra file, 4.2 MiB reclaimable out of 812 files scanned.
```

## Why

Photo libraries, download folders and project checkouts fill up with the same file saved under different names. Comparing names or sizes is unreliable, so dupfind compares content: files are bucketed by size first and only candidates in the same size bucket are hashed (SHA-256), so a mostly unique folder is barely read.

## Install

```
git clone https://github.com/eltourkyy1/dupfind.git
cd dupfind
python -m pip install .
dupfind --version
```

Or run it straight from the checkout without installing:

```
PYTHONPATH=src python -m dupfind scan .
```

## Usage

### Find duplicates

```
dupfind scan PATH [PATH ...] [--min-size BYTES] [--exclude GLOB]...
                         [--follow-symlinks] [--count-hardlinks] [--json]
```

- `--min-size 4096` skips anything smaller than 4 KiB, which is usually noise.
- `--exclude build --exclude '*.log'` skips names or paths matching a glob.
- Hard links to the same file are counted once by default, because moving one of them frees nothing. `--count-hardlinks` reports them.
- `--json` prints the full result for scripting.

Exit codes: `0` no duplicates, `1` duplicates found, `2` error.

### Move the extra copies out

```
dupfind prune PATH [PATH ...] --trash DIR [--keep first|oldest|newest] [--apply]
```

`prune` is a dry run unless you pass `--apply`. Nothing is deleted: each extra copy is moved into `DIR`, so the disk space only comes back once you empty that folder yourself.

```
$ dupfind prune ~/Pictures --trash ~/Pictures/.dupes --keep oldest
would move /home/me/Pictures/IMG_0002.jpg -> /home/me/Pictures/.dupes/IMG_0002.jpg (keeping /home/me/Pictures/IMG_0001.jpg)
Dry run: 1 files (3.1 MiB) would move into /home/me/Pictures/.dupes. Re-run with --apply.
```

`--keep` picks which copy stays: `first` (alphabetical path, the default), `oldest` or `newest` by modification time. When two files share a name, the one moved to the trash folder gets a numeric suffix instead of overwriting.

## Library use

```python
from dupfind import scan, plan_prune, apply_prune

result = scan(["/data"], min_size=1024, exclude=["*.tmp"])
for group in result.groups:
    print(group.size, [str(f.path) for f in group.files])

actions = plan_prune(result.groups, trash_dir="/data/.trash", keep="oldest")
apply_prune(actions)
```

## Tests

```
python -m unittest discover -s tests -v
```

The suite builds real temporary files, including hard links and same-size files with different content, and exercises the CLI end to end.

## Limits

- Compares file content only. It does not read inside archives or compare images that look alike.
- One file is read per size-bucket candidate, so a very large file that is a duplicate is still read in full once.
- Files that change while being scanned can be reported inconsistently.

## License

MIT. See [LICENSE](LICENSE).
