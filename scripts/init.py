#!/usr/bin/env python3
"""Initialize a repository for the day loop (the /init entry point).

Usage examples:
  python3 scripts/init.py --out . --state-repo me/my-bot-state \
      --command "hermes gateway run --accept-hooks --external-supervisor" --push

  python3 scripts/init.py --out ../my-bot --state-repo me/my-bot-state \
      --command ./run-agent.sh --public --create-state-repo --push

Use `--command` (alias `--agent-command`) for any command/workflow, not just AI;
leave it unset to set it at dispatch. The command copies the relay (workflow,
supervisor, state sync, tests, docs) into the target directory, writes SETUP.md
with the concrete values, optionally creates the private state repo, and
optionally commits/pushes the target. It never prints or stores secrets.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

EXCLUDE = {
    ".git",
    ".state",
    "run",
    "__pycache__",
    ".pytest_cache",
    ".venv",
    "*.pyc",
    "SETUP.md",
}


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if check and proc.returncode != 0:
        raise SystemExit(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stdout}")
    return proc


def gh(*args: str) -> str:
    proc = subprocess.run(["gh", *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if proc.returncode != 0:
        raise SystemExit(f"gh {' '.join(args)} failed:\n{proc.stdout}")
    return proc.stdout.strip()


def git(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return run(["git", *args], cwd=cwd, check=False)


def github_info(directory: Path) -> tuple[str, str] | None:
    remote = git("remote", "get", "origin", cwd=directory).stdout.strip()
    if remote:
        match = re.search(r"github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?", remote)
        if match:
            return match.group("owner"), match.group("repo")
    proc = subprocess.run(
        ["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"],
        cwd=directory,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        owner, _, repo = proc.stdout.strip().partition("/")
        return owner, repo
    proc = subprocess.run(["gh", "api", "user", "-q", ".login"], text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip(), directory.resolve().name
    return None


def copy_tree(source: Path, target: Path) -> None:
    if source.resolve() == target.resolve():
        print("source and target are the same directory; skipping file copy")
        return
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"refusing to copy into non-empty directory: {target} (use --force)")
    shutil.copytree(source, target, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*EXCLUDE))


def write_setup(out: Path, owner: str | None, name: str | None, state_repo: str, agent_command: str, public: bool) -> None:
    target = f"{owner}/{name}" if owner and name else "(not configured; pass --owner/--name or run inside a GitHub checkout)"
    lines = [
        "# Setup",
        "",
        "This repository was initialized with `scripts/init.py`.",
        "",
        "| Setting | Value |",
        "| --- | --- |",
        f"| Target repository | `{target}` |",
        f"| Visibility | {'public' if public else 'private'} |",
        f"| State repository | `{state_repo or '(not set; set the STATE_REPO repository variable)'}` |",
        f"| Default loop command (`LOOP_COMMAND`) | `{agent_command or '(not set; pass the loop command input or set the LOOP_COMMAND variable)'}` |",
        "",
        "## First run checklist",
        "",
        "1. Create the state repo (private) and give it at least one commit:",
        f"   `gh repo create {state_repo or '<owner>/<repo>-state'} --private --add-readme`",
        "2. In the target repository, set the repository variable `STATE_REPO` to the state repo",
        "   and, if the state repo is a different repository, add the secret `STATE_REPO_TOKEN`",
        "   (fine-grained PAT: Contents read/write on the state repo only).",
        "3. Set the repository variable `LOOP_COMMAND` to the command/workflow for one",
        "   block (any command/workflow, not just AI), or pass it at dispatch.",
        "   For a one-shot command/workflow set AGENT_MODE=task; for the optional",
        "   bounded window, also set `AGENT_COMMAND`.",
        "4. Run the demo first: Actions → Dayloop demo → Run workflow. It uses a dedicated",
        "   `state-demo` branch and needs no secrets.",
        "5. Then start the perpetual chain with Dayloop loop → Run workflow: a short block",
        "   (for example 600s), a small MAX_BLOCKS, verify the chain, and only then use",
        "   5.5h defaults. `MAX_BLOCKS=0` is unlimited by default (keeps chaining until",
        "   failure/cancel/explicit max); for a fixed 24h window, use Dayloop window instead.",
        "",
        "The relay requires a Linux runner (ubuntu-latest), a state branch that exists,",
        "and one relay per state repo/branch.  See docs/USAGE.md for the full guide,",
        "including adoption inside an existing Hermes repository.",
        "",
    ]
    (out / "SETUP.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--from", dest="source", default="", help="directory with the relay files (default: the parent of scripts/)")
    parser.add_argument("--out", default=".", help="target directory (default: current directory)")
    parser.add_argument("--owner", default="", help="GitHub owner/user for the target repo")
    parser.add_argument("--name", default="", help="GitHub repository name for the target repo")
    parser.add_argument("--state-repo", default="", help="owner/name of the private state repo")
    parser.add_argument("--command", "--agent-command", dest="agent_command", default="", help="default command/workflow for one block (any command/workflow, not just AI; e.g. bash examples/heartbeat.sh or gh workflow run <workflow>) recorded in SETUP.md")
    parser.add_argument("--public", action="store_true", help="create the target repo as public (default private)")
    parser.add_argument("--create-state-repo", action="store_true", help="create the state repo with an initial README if missing")
    parser.add_argument("--push", action="store_true", help="commit and push the target repo (creating it if needed)")
    parser.add_argument("--force", action="store_true", help="allow copying into a non-empty directory")
    args = parser.parse_args()

    source = Path(args.source).resolve() if args.source else Path(__file__).resolve().parents[1]
    out = Path(args.out).resolve()
    if not (source / "scripts" / "dayloop_supervisor.py").exists():
        raise SystemExit(f"source does not look like the relay: {source}")

    copy_tree(source, out)

    info = github_info(out if out.exists() else source)
    owner = args.owner or (info[0] if info else "")
    name = args.name or (info[1] if info else out.name)

    if args.create_state_repo or args.state_repo:
        state_repo = args.state_repo
        if args.create_state_repo:
            if not state_repo:
                raise SystemExit("--create-state-repo needs --state-repo owner/name")
            check = subprocess.run(["gh", "repo", "view", state_repo], text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if check.returncode != 0:
                print(f"Creating state repo {state_repo} (private)...")
                run(["gh", "repo", "create", state_repo, "--private", "--add-readme", "--description", "Durable state for the day loop"])
            else:
                print(f"State repo {state_repo} already exists")
        args.state_repo = state_repo

    write_setup(out, owner or None, name or None, args.state_repo, args.agent_command, args.public)

    if args.push:
        if not (out / ".git").exists():
            run(["git", "init", "-b", "main"], cwd=out)
            run(["git", "add", "-A"], cwd=out)
            run(["git", "-c", "user.name=hermes-init", "-c", "user.email=hermes-init@users.noreply.github.com", "commit", "-m", "chore: initialize day loop"], cwd=out)
        if not git("remote", "get", "origin", cwd=out).stdout.strip():
            if not owner or not name:
                raise SystemExit("--push needs --owner/--name (or a GitHub origin/remote) to create the target repo")
            repo = f"{owner}/{name}"
            check = subprocess.run(["gh", "repo", "view", repo], text=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if check.returncode != 0:
                visibility = "--public" if args.public else "--private"
                print(f"Creating target repo {repo}...")
                run(["gh", "repo", "create", repo, visibility, "--source", ".", "--push"], cwd=out)
            else:
                run(["git", "remote", "add", "origin", f"https://github.com/{repo}.git"], cwd=out)
                run(["git", "push", "-u", "origin", "main"], cwd=out)
        else:
            run(["git", "add", "-A"], cwd=out)
            status = git("status", "--porcelain", cwd=out).stdout.strip()
            if status:
                run(["git", "-c", "user.name=hermes-init", "-c", "user.email=hermes-init@users.noreply.github.com", "commit", "-m", "chore: initialize day loop"], cwd=out)
            run(["git", "push", "origin", "HEAD"], cwd=out)

    print("")
    print(f"Initialized {out}")
    if args.state_repo:
        print(f"State repo: {args.state_repo}")
    if args.agent_command:
        print(f"Loop command: {args.agent_command}")
    print("Next: set STATE_REPO (and STATE_REPO_TOKEN for a separate private state repo),")
    print("then run the demo workflow, then a short real relay run.")
    print("For an unlimited chain set MAX_BLOCKS=0 (default) and BLOCK_SECONDS=19800;")
    print("for a fixed 24h window use the Dayloop window workflow.  See SETUP.md / docs/USAGE.md.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
