#!/usr/bin/env python3
"""Run one bounded block of a day loop.

The supervisor is the piece that makes a disposable runner behave like a long
running process:

* it starts the agent command and keeps it alive until the block's wall-clock
  end (resident mode) or until it exits cleanly (task mode);
* it restarts a crashed agent up to AGENT_RESTARTS times with a small backoff;
* it snapshots the state directory every CHECKPOINT_SECONDS and once more at
  the end, so a runner disappearing does not lose the whole block;
* it writes a machine-readable block result and a heartbeat into the state
  directory, and exits with a code the workflow can use to decide whether to
  chain the next block.

Exit codes:
  0  block completed (budget, clean task exit, or a missed slot that should chain)
  3  agent failed after the allowed restarts
  4  state checkpoint/final save failed
  5  invalid configuration or internal error
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
STATE_SYNC = SCRIPT_DIR / "state_sync.sh"
SUCCESS_STATUSES = {"budget", "agent_completed", "missed"}
FAILURE_STATUSES = {"agent_failed", "checkpoint_failed", "final_save_failed", "internal_error"}


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def to_native_path(value: str) -> str:
    """On Windows, turn a /c/... POSIX path into C:/... so bash and Python agree."""
    if os.name != "nt":
        return value
    match = re.match(r"^/([A-Za-z])/(.*)$", value)
    if match:
        return f"{match.group(1).upper()}:/{match.group(2)}"
    return value


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(run_dir: Path, message: str) -> None:
    line = f"[dayloop] {utc_now()} {message}"
    print(line, flush=True)
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        with (run_dir / "supervisor.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except OSError:
        pass


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _taskkill(proc: subprocess.Popen, force: bool) -> None:
    cmd = ["taskkill", "/PID", str(proc.pid), "/T"] + (["/F"] if force else [])
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the agent and its children (POSIX process group / Windows taskkill)."""
    if os.name == "posix":
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    else:
        # taskkill /T kills the whole tree; proc.kill() would leave children.
        _taskkill(proc, True)


def stop_agent(proc: subprocess.Popen | None, grace_seconds: int) -> tuple[int | None, bool]:
    if proc is None or proc.poll() is not None:
        return (proc.returncode if proc is not None else None), False
    # Windows has no process-group signals; keep the grace short so a wrapper
    # that does not forward TERM cannot stall the block.
    grace_seconds = min(grace_seconds, 5) if os.name != "posix" else grace_seconds
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        else:
            # /T before /F: terminate the whole tree while the root still exists,
            # otherwise the agent can be orphaned and keep the output pipe open.
            _taskkill(proc, False)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        return proc.wait(timeout=grace_seconds), False
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return proc.returncode, True


def run_state_save() -> tuple[bool, str]:
    if not STATE_SYNC.exists():
        return False, f"missing {STATE_SYNC}"
    try:
        proc = subprocess.run(
            ["bash", str(STATE_SYNC), "save"],
            env=os.environ.copy(),
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        return False, "state save timed out"
    output = (proc.stdout or "").strip()
    if proc.returncode != 0:
        return False, f"state save exited {proc.returncode}: {output[-2000:]}"
    return True, output


def heartbeat(run_dir: Path, result: dict[str, Any], pid: int | None) -> None:
    payload = dict(result)
    payload.update(
        {
            "pid": pid,
            "heartbeat_epoch": int(time.time()),
            "heartbeat_iso": utc_now(),
            "alive": pid is not None,
        }
    )
    write_json(run_dir / "heartbeat.json", payload)


def main() -> int:
    run_dir = Path(to_native_path(os.environ.get("RUN_DIR") or str(Path.cwd() / "run")))
    run_dir.mkdir(parents=True, exist_ok=True)
    result_path = Path(
        os.environ.get("BLOCK_RESULT_PATH") or run_dir / f"block-{env_int('BLOCK_INDEX', 0)}.json"
    )

    block_index = env_int("BLOCK_INDEX", 0)
    block_start = env_int("BLOCK_START_EPOCH", 0)
    block_end = env_int("BLOCK_END_EPOCH", 0)
    run_start = env_int("RUN_START_EPOCH", block_start)
    run_id = os.environ.get("RUN_ID") or f"{run_start}-{block_index}"
    agent_command = os.environ.get("AGENT_COMMAND", "").strip()
    agent_mode = os.environ.get("AGENT_MODE", "resident").strip().lower()
    max_restarts = max(0, env_int("AGENT_RESTARTS", 2))
    checkpoint_seconds = max(0, env_int("CHECKPOINT_SECONDS", 300))
    margin = env_int("SHUTDOWN_MARGIN_SECONDS", 120)
    if block_end > block_start:
        # Keep a shutdown window but never consume most of a tiny test block.
        margin = min(margin, max(5, (block_end - block_start) // 10))
    margin = max(1, margin)
    lag_grace = max(0, env_int("BLOCK_LAG_GRACE_SECONDS", 900))
    on_failure = os.environ.get("ON_FAILURE", "stop").strip().lower()
    is_last = os.environ.get("IS_LAST", "false").strip().lower() == "true"
    demo_fail_block = env_int("DEMO_FAIL_BLOCK", -1)

    result: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "block_index": block_index,
        "block_start_epoch": block_start,
        "block_end_epoch": block_end,
        "run_start_epoch": run_start,
        "is_last": is_last,
        "started_at": utc_now(),
        "finished_at": "",
        "status": "internal_error",
        "ok": False,
        "should_chain": False,
        "agent_exit": None,
        "restarts": 0,
        "checkpoints": 0,
        "checkpoint_failures": 0,
        "final_save_ok": False,
        "forced_kill": False,
        "agent_seconds": 0.0,
        "error": "",
    }

    proc: subprocess.Popen | None = None
    agent_started = 0.0
    last_checkpoint = 0.0
    stopping = False

    def finish(status: str, error: str = "", agent_exit: int | None = None) -> int:
        nonlocal proc, stopping, result
        result.update(
            {
                "status": status,
                "ok": status in SUCCESS_STATUSES,
                "finished_at": utc_now(),
                "agent_exit": agent_exit if agent_exit is not None else result.get("agent_exit"),
                "final_save_ok": bool(result.get("final_save_ok")),
                "error": error,
            }
        )
        if status in SUCCESS_STATUSES:
            result["should_chain"] = (not is_last) and status != "behind_schedule"
        elif on_failure == "continue" and not is_last and status != "behind_schedule":
            result["should_chain"] = True
        else:
            result["should_chain"] = False

        if proc is not None and proc.poll() is None:
            stopping = True
            _, forced = stop_agent(proc, grace_seconds=30)
            result["forced_kill"] = result.get("forced_kill") or forced
        if result.get("agent_pid") and not result.get("agent_seconds"):
            result["agent_seconds"] = max(0.0, time.monotonic() - agent_started)

        # Write the result before the final snapshot so the snapshot contains it.
        write_json(result_path, result)

        # Always attempt a final snapshot, including after a failure.
        ok, output = run_state_save()
        result["final_save_ok"] = ok
        if not ok and status in SUCCESS_STATUSES:
            # The block ran, but durable state did not persist.  Treat that as
            # a failure so the relay does not silently continue on stale state.
            result["status"] = "final_save_failed"
            result["ok"] = False
            result["should_chain"] = False
            result["error"] = (result.get("error") + " " + output)[-2000:]
            status = "final_save_failed"

        write_json(result_path, result)

        # The first snapshot contains the pre-update result (with
        # final_save_ok=false).  Save once more so the durable copy carries the
        # true status; the block itself is already safe if this second save
        # fails, so it is logged rather than escalated.
        if ok and status in SUCCESS_STATUSES:
            ok2, output2 = run_state_save()
            if not ok2:
                log(run_dir, f"post-result state save failed: {output2[-1000:]}")
        log(
            run_dir,
            f"block={block_index} status={result['status']} ok={str(result['ok']).lower()} "
            f"restarts={result['restarts']} checkpoints={result['checkpoints']} "
            f"final_save_ok={str(result['final_save_ok']).lower()} "
            f"should_chain={str(result['should_chain']).lower()} "
            f"agent_exit={result['agent_exit']} seconds={result['agent_seconds']:.1f}",
        )
        if status == "agent_failed":
            return 3
        if status in ("checkpoint_failed", "final_save_failed"):
            return 4
        if status == "internal_error":
            return 5
        return 0

    try:
        if not agent_command:
            return finish("internal_error", "AGENT_COMMAND is empty")
        if agent_mode not in ("resident", "task"):
            return finish("internal_error", f"AGENT_MODE must be resident or task, got {agent_mode!r}")
        if block_end <= block_start:
            return finish("internal_error", "BLOCK_END_EPOCH must be later than BLOCK_START_EPOCH")
        if demo_fail_block == block_index:
            return finish("agent_failed", f"demo: intentional failure on block {block_index}", agent_exit=1)

        now = int(time.time())
        if now < block_start:
            log(run_dir, f"waiting for block {block_index} slot ({block_start} > now {now})")
            while int(time.time()) < block_start:
                time.sleep(1.0)
            now = int(time.time())

        if now > block_end + lag_grace:
            return finish(
                "behind_schedule",
                f"block {block_index} ended {now - block_end}s ago; "
                f"grace is {lag_grace}s, not catching up",
            )
        if now >= block_end:
            return finish("missed", f"block {block_index} ended before the agent started")

        hard_stop = block_end - margin
        if hard_stop <= block_start:
            hard_stop = max(block_start + 1, block_end - 30)

        log(
            run_dir,
            f"start block={block_index} run={run_id} mode={agent_mode} "
            f"slot={block_start}..{block_end} hard_stop={hard_stop} "
            f"restarts={max_restarts} checkpoint={checkpoint_seconds}s",
        )
        last_checkpoint = time.monotonic()
        restarts = 0
        checkpoint_failures = 0
        checkpoints = 0
        agent_exit: int | None = None

        while True:
            if int(time.time()) >= hard_stop:
                return finish("budget", "block budget reached")

            if proc is None:
                agent_env = os.environ.copy()
                agent_env.update(
                    {
                        "BLOCK_INDEX": str(block_index),
                        "BLOCK_START_EPOCH": str(block_start),
                        "BLOCK_END_EPOCH": str(block_end),
                        "BLOCK_SECONDS": str(block_end - block_start),
                        "RUN_ID": run_id,
                        "RUN_DIR": to_native_path(str(run_dir)),
                        "TASK_FILE": os.environ.get("TASK_FILE", ""),
                        "STATE_DIR": os.environ.get("STATE_DIR", ""),
                        "WORKSPACE": os.environ.get("WORKSPACE", str(Path.cwd())),
                        "AGENT_MODE": agent_mode,
                    }
                )
                log(run_dir, f"starting agent: {agent_command}")
                try:
                    proc = subprocess.Popen(
                        ["bash", "-lc", agent_command],
                        cwd=agent_env.get("WORKSPACE") or None,
                        env=agent_env,
                        start_new_session=(os.name == "posix"),
                    )
                except OSError as exc:
                    proc = None
                    restarts += 1
                    result["restarts"] = restarts
                    if restarts > max_restarts:
                        return finish("agent_failed", f"could not start agent: {exc}", agent_exit=None)
                    time.sleep(min(2 ** (restarts - 1), 30))
                    continue
                agent_started = time.monotonic()
                result["agent_pid"] = proc.pid
                heartbeat(run_dir, result, proc.pid)

            wait_seconds = min(1.0, max(0.0, hard_stop - time.time()))
            try:
                agent_exit = proc.wait(timeout=wait_seconds)  # type: ignore[union-attr]
            except subprocess.TimeoutExpired:
                agent_exit = None

            if agent_exit is not None:
                result["agent_exit"] = agent_exit
                result["agent_seconds"] = time.monotonic() - agent_started
                graceful_end = stopping or (
                    agent_exit == 0 and int(time.time()) >= hard_stop - 5
                )
                if agent_mode == "task" and agent_exit == 0:
                    return finish("agent_completed", agent_exit=agent_exit)
                if graceful_end:
                    return finish("budget", "agent exited cleanly at the block boundary", agent_exit=agent_exit)
                restarts += 1
                result["restarts"] = restarts
                log(
                    run_dir,
                    f"agent exited code={agent_exit} before the slot ended "
                    f"(restart {restarts}/{max_restarts})",
                )
                if restarts > max_restarts:
                    return finish(
                        "agent_failed",
                        f"agent exited with {agent_exit} after {restarts} restarts",
                        agent_exit=agent_exit,
                    )
                time.sleep(min(2 ** (restarts - 1), 30))
                proc = None
                continue

            # Still running: periodic checkpoint.
            if checkpoint_seconds > 0 and time.monotonic() - last_checkpoint >= checkpoint_seconds:
                ok, output = run_state_save()
                checkpoints += 1
                result["checkpoints"] = checkpoints
                if ok:
                    checkpoint_failures = 0
                    log(run_dir, f"checkpoint {checkpoints} saved")
                else:
                    checkpoint_failures += 1
                    result["checkpoint_failures"] = checkpoint_failures
                    log(run_dir, f"checkpoint {checkpoints} FAILED: {output[-1000:]}")
                    if checkpoint_failures >= 2:
                        return finish(
                            "checkpoint_failed",
                            "state save failed twice; refusing to continue on stale state",
                        )
                last_checkpoint = time.monotonic()
                heartbeat(run_dir, result, proc.pid if proc is not None else None)

    except KeyboardInterrupt:
        return finish("internal_error", "supervisor interrupted")
    except Exception as exc:  # pragma: no cover - defensive
        return finish("internal_error", f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
