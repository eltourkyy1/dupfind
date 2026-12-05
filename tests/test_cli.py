"""Tests for the dupfind command line interface."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "dupfind", *args],
        cwd=str(ROOT),
        env={"PYTHONPATH": str(SRC), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "a.txt").write_bytes(b"duplicate body")
        (self.root / "b.txt").write_bytes(b"duplicate body")
        (self.root / "unique.txt").write_bytes(b"only one of me")

    def tearDown(self):
        self._tmp.cleanup()

    def test_scan_exit_code_one_when_duplicates_exist(self):
        result = run_cli("scan", str(self.root))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("duplicate groups", result.stdout)

    def test_scan_exit_code_zero_when_clean(self):
        empty = self.root / "empty"
        empty.mkdir()
        (empty / "one.txt").write_bytes(b"just one")
        result = run_cli("scan", str(empty))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No duplicates found", result.stdout)

    def test_scan_json_output(self):
        result = run_cli("scan", "--json", str(self.root))
        payload = json.loads(result.stdout)
        self.assertEqual(payload["duplicate_groups"], 1)
        self.assertEqual(payload["duplicate_files"], 1)
        self.assertEqual(len(payload["groups"][0]["files"]), 2)

    def test_prune_without_apply_moves_nothing(self):
        result = run_cli("prune", str(self.root), "--trash", str(self.root / "trash"))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Dry run", result.stdout)
        self.assertTrue((self.root / "b.txt").exists())
        self.assertFalse((self.root / "trash").exists())

    def test_prune_apply_moves_duplicate(self):
        result = run_cli(
            "prune", str(self.root), "--trash", str(self.root / "trash"), "--apply"
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertFalse((self.root / "b.txt").exists())
        self.assertTrue((self.root / "a.txt").exists())
        self.assertEqual((self.root / "trash" / "b.txt").read_bytes(), b"duplicate body")

    def test_missing_path_is_an_error(self):
        result = run_cli("scan", "/definitely/not/here")
        self.assertEqual(result.returncode, 2)
        self.assertIn("path does not exist", result.stderr)


if __name__ == "__main__":
    unittest.main()
