"""Tests for the dupfind scanning and pruning logic."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from dupfind import scanner  # noqa: E402
from dupfind.scanner import DupfindError, hash_file, plan_prune, scan  # noqa: E402


def write(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


class HashTests(unittest.TestCase):
    def test_hash_matches_known_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp) / "a.txt", b"abc")
            self.assertEqual(
                hash_file(path),
                "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            )

    def test_small_chunk_size_gives_same_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(Path(tmp) / "big.bin", b"x" * 5000)
            self.assertEqual(hash_file(path, chunk_size=7), hash_file(path))


class ScanTests(unittest.TestCase):
    def test_finds_duplicates_and_reports_waste(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "one.txt", b"same content")
            write(root / "nested" / "two.txt", b"same content")
            write(root / "three.txt", b"different")

            result = scan([root])

            self.assertEqual(len(result.groups), 1)
            group = result.groups[0]
            self.assertEqual(len(group.files), 2)
            self.assertEqual(group.size, len(b"same content"))
            self.assertEqual(result.duplicate_files, 1)
            self.assertEqual(result.wasted_bytes, len(b"same content"))
            self.assertEqual(result.files_scanned, 3)

    def test_same_size_different_content_is_not_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "a.txt", b"aaaa")
            write(root / "b.txt", b"bbbb")
            self.assertEqual(scan([root]).groups, [])

    def test_min_size_skips_small_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "a.txt", b"tiny")
            write(root / "b.txt", b"tiny")
            write(root / "c.bin", b"x" * 4096)
            write(root / "d.bin", b"x" * 4096)

            result = scan([root], min_size=1024)

            self.assertEqual(len(result.groups), 1)
            self.assertEqual(result.groups[0].size, 4096)

    def test_exclude_skips_matching_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "keep" / "a.txt", b"dup")
            write(root / "keep" / "b.txt", b"dup")
            write(root / "build" / "c.txt", b"dup")
            write(root / "build" / "d.txt", b"dup")

            result = scan([root], exclude=["build"])

            self.assertEqual(len(result.groups), 1)
            self.assertEqual(len(result.groups[0].files), 2)
            for entry in result.groups[0].files:
                self.assertIn("keep", entry.path.parts)

    def test_exclude_glob_on_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "a.log", b"dup")
            write(root / "b.log", b"dup")
            write(root / "c.txt", b"dup")
            write(root / "d.txt", b"dup")

            result = scan([root], exclude=["*.log"])

            self.assertEqual(len(result.groups), 1)
            self.assertTrue(all(entry.path.suffix == ".txt" for entry in result.groups[0].files))

    def test_single_file_path_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "a.txt", b"dup")
            write(root / "b.txt", b"dup")
            result = scan([root / "a.txt"])
            self.assertEqual(result.files_scanned, 1)
            self.assertEqual(result.groups, [])

    def test_missing_path_raises(self):
        with self.assertRaises(DupfindError):
            scan(["/definitely/not/here"])

    def test_hardlinks_counted_once_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = write(root / "a.txt", b"linked content")
            link = root / "b.txt"
            try:
                link.hardlink_to(original)
            except (OSError, AttributeError):
                self.skipTest("hard links are not supported on this filesystem")

            self.assertEqual(scan([root]).groups, [])

            counted = scan([root], count_hardlinks=True)
            self.assertEqual(len(counted.groups), 1)
            self.assertEqual(len(counted.groups[0].files), 2)

    def test_groups_sorted_by_wasted_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "small1", b"aa")
            write(root / "small2", b"aa")
            write(root / "big1", b"b" * 5000)
            write(root / "big2", b"b" * 5000)
            write(root / "big3", b"b" * 5000)

            groups = scan([root]).groups

            self.assertEqual(groups[0].size, 5000)
            self.assertEqual(groups[0].wasted_bytes, 10000)


class PruneTests(unittest.TestCase):
    def test_plan_keeps_first_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "a.txt", b"dup")
            write(root / "b.txt", b"dup")
            groups = scan([root]).groups

            actions = plan_prune(groups, trash_dir=root / "trash")

            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0].kept.name, "a.txt")
            self.assertEqual(actions[0].path.name, "b.txt")
            self.assertEqual(actions[0].destination, root / "trash" / "b.txt")

    def test_plan_newest_keeps_latest_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = write(root / "old.txt", b"dup")
            new = write(root / "new.txt", b"dup")
            import os

            os.utime(old, (1_000_000, 1_000_000))
            os.utime(new, (2_000_000, 2_000_000))
            groups = scan([root]).groups

            actions = plan_prune(groups, trash_dir=root / "trash", keep="newest")

            self.assertEqual(len(actions), 1)
            self.assertEqual(actions[0].kept.name, "new.txt")
            self.assertEqual(actions[0].path.name, "old.txt")

    def test_plan_rejects_unknown_strategy(self):
        with self.assertRaises(DupfindError):
            plan_prune([], trash_dir="trash", keep="biggest")

    def test_apply_moves_files_and_leaves_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "a.txt", b"dup")
            write(root / "b.txt", b"dup")
            groups = scan([root]).groups
            actions = plan_prune(groups, trash_dir=root / "trash")

            moved = scanner.apply_prune(actions)

            self.assertEqual(len(moved), 1)
            self.assertTrue((root / "a.txt").exists())
            self.assertFalse((root / "b.txt").exists())
            self.assertEqual((root / "trash" / "b.txt").read_bytes(), b"dup")

    def test_destination_collision_gets_a_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "x" / "same.txt", b"one")
            write(root / "y" / "same.txt", b"one")
            write(root / "z" / "same.txt", b"one")
            groups = scan([root]).groups

            actions = plan_prune(groups, trash_dir=root / "trash")

            destinations = [action.destination for action in actions]
            self.assertEqual(len(destinations), 2)
            self.assertEqual(len(set(destinations)), 2)


if __name__ == "__main__":
    unittest.main()
