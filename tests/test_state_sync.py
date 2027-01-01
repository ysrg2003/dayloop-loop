#!/usr/bin/env python3
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE_SYNC = ROOT / "scripts" / "state_sync.sh"


class StateSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dayloop-sync-"))
        self.workspace = self.tmp / "workspace"
        self.state = self.tmp / "state"
        self.remote = self.tmp / "remote.git"
        self.workspace.mkdir()
        self.state.mkdir()
        self.git(self.tmp, "init", "--bare", "-q", str(self.remote))
        self.git(self.state, "init", "-b", "main", "-q")
        (self.state / "README.md").write_text("state\n", encoding="utf-8")
        self.git(self.state, "add", "README.md")
        self.git(self.state, "-c", "user.name=t", "-c", "user.email=t@e", "commit", "-m", "init", "-q")
        self.git(self.state, "remote", "add", "origin", str(self.remote))
        self.git(self.state, "push", "-u", "origin", "main", "-q")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, cwd, *args):
        proc = subprocess.run(["git", *args], cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def sync(self, action, prefix="", items="config.yaml"):
        env = os.environ.copy()
        env.update(
            {
                "WORKSPACE": str(self.workspace),
                "STATE_DIR": str(self.state),
                "STATE_BRANCH": "main",
                "STATE_ITEMS": items,
                "STATE_PREFIX": prefix,
                "STATE_REPO_TOKEN": "",
            }
        )
        return subprocess.run(["bash", str(STATE_SYNC), action], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, check=False)

    def test_prefix_roundtrip(self):
        (self.workspace / ".hermes").mkdir()
        (self.workspace / ".hermes" / "config.yaml").write_text("v1\n", encoding="utf-8")
        (self.workspace / "run").mkdir()
        (self.workspace / "run" / "marker.txt").write_text("r1\n", encoding="utf-8")

        saved = self.sync("save", prefix=".hermes", items="config.yaml")
        self.assertEqual(saved.returncode, 0, saved.stdout)
        self.assertEqual((self.state / "snapshot" / ".hermes" / "config.yaml").read_text(), "v1\n")
        self.assertEqual((self.state / "snapshot" / "run" / "marker.txt").read_text(), "r1\n")

        (self.workspace / ".hermes" / "config.yaml").write_text("v2\n", encoding="utf-8")
        (self.workspace / "run" / "marker.txt").write_text("r2\n", encoding="utf-8")
        restored = self.sync("restore", prefix=".hermes", items="config.yaml")
        self.assertEqual(restored.returncode, 0, restored.stdout)
        self.assertEqual((self.workspace / ".hermes" / "config.yaml").read_text(), "v1\n")
        self.assertEqual((self.workspace / "run" / "marker.txt").read_text(), "r1\n")

    def test_no_prefix_roundtrip(self):
        (self.workspace / "run").mkdir()
        (self.workspace / "run" / "marker.txt").write_text("r1\n", encoding="utf-8")
        (self.workspace / "extra.yaml").write_text("e1\n", encoding="utf-8")

        saved = self.sync("save", prefix="", items="extra.yaml")
        self.assertEqual(saved.returncode, 0, saved.stdout)
        self.assertEqual((self.state / "snapshot" / "extra.yaml").read_text(), "e1\n")
        self.assertEqual((self.state / "snapshot" / "run" / "marker.txt").read_text(), "r1\n")

        (self.workspace / "extra.yaml").write_text("e2\n", encoding="utf-8")
        (self.workspace / "run" / "marker.txt").write_text("r2\n", encoding="utf-8")
        restored = self.sync("restore", prefix="", items="extra.yaml")
        self.assertEqual(restored.returncode, 0, restored.stdout)
        self.assertEqual((self.workspace / "extra.yaml").read_text(), "e1\n")
        self.assertEqual((self.workspace / "run" / "marker.txt").read_text(), "r1\n")


if __name__ == "__main__":
    unittest.main()
