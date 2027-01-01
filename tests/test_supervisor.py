#!/usr/bin/env python3
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUPERVISOR = ROOT / "scripts" / "dayloop_supervisor.py"
STATE_SYNC = ROOT / "scripts" / "state_sync.sh"
DEMO_AGENT = ROOT / "examples" / "demo_agent.sh"


def posix(path: Path) -> str:
    """Translate a Windows path to the /c/... form bash expects."""
    text = str(path).replace("\\", "/")
    if len(text) > 2 and text[1] == ":":
        text = "/" + text[0].lower() + text[2:]
    return text


def run(cmd, **kwargs):
    if os.environ.get("DAYLOOP_DEBUG"):
        return subprocess.run(cmd, check=False, **kwargs)
    return subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False, **kwargs)


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dayloop-test-"))
        self.workspace = self.tmp / "workspace"
        self.state = self.tmp / "state"
        self.remote = self.tmp / "remote.git"
        self.workspace.mkdir()
        self.make_state_repo()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, cwd, *args):
        proc = run(["git", *args], cwd=cwd)
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def make_state_repo(self):
        self.state.mkdir()
        self.git(self.tmp, "init", "--bare", str(self.remote))
        self.git(self.state, "init", "-b", "main")
        (self.state / "README.md").write_text("state\n", encoding="utf-8")
        self.git(self.state, "add", "README.md")
        self.git(self.state, "-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-m", "init")
        self.git(self.state, "remote", "add", "origin", str(self.remote))
        self.git(self.state, "push", "-u", "origin", "main")

    def base_env(self):
        return {
            "PATH": os.environ.get("PATH", ""),
            "WORKSPACE": str(self.workspace),
            "STATE_DIR": str(self.state),
            "STATE_BRANCH": "main",
            "STATE_ITEMS": ".hermes",
            "STATE_REPO_TOKEN": "",
            "RUN_DIR": posix(self.workspace / "run"),
            "RUN_ID": "test-run",
            "AGENT_MODE": "resident",
            "AGENT_RESTARTS": "1",
            "CHECKPOINT_SECONDS": "2",
            "SHUTDOWN_MARGIN_SECONDS": "1",
            "BLOCK_LAG_GRACE_SECONDS": "60",
            "TASK_FILE": str(ROOT / "tasks" / "daily.md"),
            "ON_FAILURE": "stop",
            "AGENT_COMMAND": f"bash {posix(DEMO_AGENT)}",
        }

    def run_block(self, index, start, seconds, is_last, **overrides):
        env = os.environ.copy()
        env.update(self.base_env())
        env.update(
            {
                "BLOCK_INDEX": str(index),
                "BLOCK_START_EPOCH": str(start),
                "BLOCK_END_EPOCH": str(start + seconds),
                "BLOCK_SECONDS": str(seconds),
                "IS_LAST": "true" if is_last else "false",
                "BLOCK_RESULT_PATH": str(self.workspace / "run" / f"block-{index}.json"),
                "RUN_ID": f"test-run-{index}",
            }
        )
        for key, value in overrides.items():
            env[key] = str(value)
        return run(["python3", str(SUPERVISOR)], env=env, cwd=str(self.workspace))

    def restore(self):
        env = os.environ.copy()
        env.update(self.base_env())
        return run(["bash", str(STATE_SYNC), "restore"], env=env, cwd=str(self.workspace))

    def test_resident_budget_saves_state_and_next_block_sees_it(self):
        start0 = int(time.time()) + 1
        first = self.run_block(0, start0, 6, is_last=False)
        self.assertEqual(first.returncode, 0, first.stdout)
        result0 = json.loads((self.workspace / "run" / "block-0.json").read_text())
        self.assertEqual(result0["status"], "budget")
        self.assertTrue(result0["ok"])
        self.assertTrue(result0["final_save_ok"])
        self.assertTrue(result0["should_chain"])
        self.assertGreaterEqual(result0["checkpoints"], 1)

        # Simulate the workflow's state restore before the next block.
        restored = self.restore()
        self.assertEqual(restored.returncode, 0, restored.stdout)

        # Give block 1 a fresh slot so the restore/reset time cannot make it "missed".
        start1 = int(time.time()) + 5
        second = self.run_block(1, start1, 5, is_last=True, DEMO_TICKS=0)
        self.assertEqual(second.returncode, 0, second.stdout)
        result1 = json.loads((self.workspace / "run" / "block-1.json").read_text())
        self.assertEqual(result1["status"], "budget")
        self.assertFalse(result1["should_chain"])
        log = (self.workspace / "run" / "block-1.log").read_text()
        self.assertIn("carried=block=0", log)
        self.assertTrue((self.state / "snapshot" / "run" / "block-1.json").exists())

    def test_agent_failure_does_not_chain(self):
        start = int(time.time()) + 1
        proc = self.run_block(
            0, start, 60, is_last=False,
            DEMO_FAIL_BLOCK=0, AGENT_RESTARTS=0,
        )
        self.assertEqual(proc.returncode, 3, proc.stdout)
        result = json.loads((self.workspace / "run" / "block-0.json").read_text())
        self.assertEqual(result["status"], "agent_failed")
        self.assertFalse(result["ok"])
        self.assertFalse(result["should_chain"])
        self.assertEqual(result["agent_exit"], 1)

    def test_task_mode_completes_before_the_slot_ends(self):
        start = int(time.time()) + 1
        proc = self.run_block(
            0, start, 600, is_last=True,
            AGENT_MODE="task", DEMO_TICKS=1,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout)
        result = json.loads((self.workspace / "run" / "block-0.json").read_text())
        self.assertEqual(result["status"], "agent_completed")
        self.assertTrue(result["ok"])
        self.assertLess(result["agent_seconds"], 30)
        self.assertTrue(result["final_save_ok"])


if __name__ == "__main__":
    unittest.main()
