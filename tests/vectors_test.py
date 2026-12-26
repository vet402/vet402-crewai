"""Run shell.json vectors in one Node process (parity with checks.mjs)."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().with_name("vectors_runner.mjs")
CORE = RUNNER.parents[3] / "core" / "repo"


class VectorTest(unittest.TestCase):
    def test_shell_vectors(self) -> None:
        if not CORE.is_dir():
            self.skipTest("the guard-core sources are not next to this repository")
        done = subprocess.run(["node", str(RUNNER)], capture_output=True, text=True, timeout=120)
        if done.returncode != 0:
            self.fail((done.stderr or done.stdout)[-4000:])
        self.assertIn("vectors_ok", done.stdout)


if __name__ == "__main__":
    unittest.main()
