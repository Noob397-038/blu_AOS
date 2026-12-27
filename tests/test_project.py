"""Checks on the repository itself: the testing rules have to survive a fresh clone."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import qt_support  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


class RepositoryRuleTests(unittest.TestCase):
    def test_pre_commit_hook_runs_the_full_suite_and_is_executable(self):
        hook = ROOT / ".githooks" / "pre-commit"
        self.assertTrue(hook.is_file())
        self.assertTrue(os.access(hook, os.X_OK), "hook must be executable")
        text = hook.read_text()
        self.assertTrue(text.startswith("#!/bin/sh"))
        self.assertIn("python3 -m unittest discover tests", text)
        self.assertIn("exit 1", text)  # a failing suite must block the commit
        self.assertIn("PYTHONFAULTHANDLER=1", text)  # and a run that crashes says where it crashed

    def _run_hook_in_scratch_repo(self, test_body: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", repo], check=True)
            tests = Path(repo) / "tests"
            tests.mkdir()
            (tests / "test_x.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        " + test_body + "\n"
            )
            return subprocess.run(
                [str(ROOT / ".githooks" / "pre-commit")], cwd=repo, capture_output=True, text=True, timeout=60
            )

    def test_hook_lets_a_passing_suite_through(self):
        self.assertEqual(self._run_hook_in_scratch_repo("self.assertTrue(True)").returncode, 0)

    def test_hook_blocks_a_failing_suite(self):
        result = self._run_hook_in_scratch_repo("self.fail('broken')")
        self.assertEqual(result.returncode, 1)
        self.assertIn("commit aborted", result.stdout)

    def test_readme_documents_the_setup_flag_and_the_first_boot_rules(self):
        readme = (ROOT / "README.md").read_text()
        self.assertIn("--setup", readme)
        self.assertIn("setup_complete", readme)

    def test_readme_tells_a_fresh_clone_how_to_enable_the_hook(self):
        self.assertIn("git config core.hooksPath .githooks", (ROOT / "README.md").read_text())


if __name__ == "__main__":
    unittest.main()
