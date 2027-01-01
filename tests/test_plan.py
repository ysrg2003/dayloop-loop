#!/usr/bin/env python3
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "scripts" / "plan.py"


def run_plan(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["python3", str(PLAN), *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )


class PlanTests(unittest.TestCase):
    def test_24h_with_5_5h_blocks_produces_five_blocks(self):
        proc = run_plan(
            "--start-epoch", "0",
            "--end-epoch", "86400",
            "--block-seconds", "19800",
            "--max-blocks", "5",
            "--index", "4",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plan = json.loads(proc.stdout)
        self.assertTrue(plan["ok"])
        self.assertEqual(len(plan["blocks"]), 5)
        self.assertEqual(sum(b["seconds"] for b in plan["blocks"]), 86400)
        self.assertEqual(plan["blocks"][0]["seconds"], 19800)
        self.assertEqual(plan["blocks"][3]["seconds"], 19800)
        self.assertEqual(plan["blocks"][4]["seconds"], 7200)  # 2h tail
        self.assertTrue(plan["blocks"][-1]["last"])
        self.assertFalse(plan["blocks"][3]["last"])
        self.assertEqual(plan["selected"]["index"], 4)
        self.assertEqual(plan["covered_seconds"], 86400)
        self.assertEqual(plan["missing_seconds"], 0)

    def test_blocks_are_contiguous_and_start_at_zero(self):
        proc = run_plan(
            "--start-epoch", "0",
            "--end-at", "1970-01-02T00:00:00Z",
            "--block-seconds", "600",
            "--max-blocks", "1000",
            "--index", "0",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plan = json.loads(proc.stdout)
        previous_end = None
        for block in plan["blocks"]:
            if previous_end is not None:
                self.assertEqual(block["start_epoch"], previous_end)
            previous_end = block["end_epoch"]
        self.assertEqual(previous_end, int(plan["end_epoch"]))
        self.assertTrue(all(b["seconds"] >= 600 for b in plan["blocks"]))

    def test_insufficient_max_blocks_fails(self):
        proc = run_plan(
            "--start-epoch", "0",
            "--end-epoch", "86400",
            "--block-seconds", "19800",
            "--max-blocks", "4",
            "--index", "0",
        )
        self.assertEqual(proc.returncode, 3)
        plan = json.loads(proc.stdout)
        self.assertFalse(plan["ok"])
        self.assertTrue(any("uncovered" in e for e in plan["errors"]))

    def test_small_tail_is_absorbed(self):
        # 6h with 5.5h blocks and 2 blocks: one 5.5h block plus a 30m tail.
        proc = run_plan(
            "--start-epoch", "0",
            "--end-epoch", "21600",
            "--block-seconds", "19800",
            "--max-blocks", "2",
            "--index", "1",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plan = json.loads(proc.stdout)
        self.assertEqual([b["seconds"] for b in plan["blocks"]], [19800, 1800])

    def test_short_window_is_one_block(self):
        proc = run_plan(
            "--start-epoch", "0",
            "--duration-seconds", "300",
            "--block-seconds", "19800",
            "--max-blocks", "5",
            "--index", "0",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        plan = json.loads(proc.stdout)
        self.assertEqual(len(plan["blocks"]), 1)
        self.assertEqual(plan["blocks"][0]["seconds"], 300)
        self.assertTrue(plan["blocks"][0]["last"])

    def test_invalid_window(self):
        proc = run_plan(
            "--start-epoch", "100",
            "--end-epoch", "100",
            "--block-seconds", "60",
            "--max-blocks", "2",
            "--index", "0",
        )
        self.assertEqual(proc.returncode, 3)
        self.assertFalse(json.loads(proc.stdout)["ok"])

    def test_quiet_output_is_shell_assignments(self):
        proc = run_plan(
            "--start-epoch", "0",
            "--end-epoch", "86400",
            "--block-seconds", "19800",
            "--max-blocks", "5",
            "--index", "1",
            "--quiet",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("BLOCK_INDEX=1", proc.stdout)
        self.assertIn("IS_LAST=false", proc.stdout)


if __name__ == "__main__":
    unittest.main()
