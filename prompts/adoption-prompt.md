# Adoption prompt for an AI agent — Dayloop unlimited system

Copy everything in this block into your AI agent's context/user message. It is
self-contained; the agent can also read the linked docs/repo.

---

You are integrating the "Dayloop" unlimited self-chaining GitHub Actions system
into this project. The ready system is:
https://github.com/ysrg2003/dayloop-loop
(the old name hermes-24h-loop redirects to it).

What it is: a GitHub Actions runner that executes one command/workflow per
block (default 5.5h, max 19800s), saves state in a git state repo, dispatches
the next block with repository_dispatch, and continues indefinitely when
MAX_BLOCKS=0. It stops when a block fails with ON_FAILURE=stop, when you cancel,
or when MAX_BLOCKS is reached. It is NOT AI-specific: it can run any shell
command, long-running service, or GitHub workflow. The optional bounded 24h
window uses dayloop-window.yml + scripts/plan.py.

Your job:

1. Inspect the target project and the system docs
   (README.md, docs/USAGE.md, docs/AGENT-ADOPTION.md, prompts/adoption-prompt.md).
   Identify the command/workflow to run continuously and whether it is
   long-running/resident or one-shot. If it is a GitHub workflow, the command
   can be `gh workflow run <workflow>` (or a repository_dispatch). For a one-shot
   command/workflow set AGENT_MODE=task so the block ends when it exits and the
   loop continues with the next block; for a long-running service keep
   AGENT_MODE=resident (default). Do not assume an AI agent is required.

2. Preflight: confirm Actions is enabled, the runner is Linux
   (ubuntu-latest), `gh auth` is valid, the target repo exists, a private state
   repo (or the same repo/branch for a test) has at least one commit, and a
   fine-grained PAT with Contents: read/write on the state repo only (+ Metadata:
   read) is available as STATE_REPO_TOKEN if the state repo is separate and
   GITHUB_TOKEN is not enough. Never print or commit secrets.

3. Install: prefer
   `python3 scripts/init.py --out <target> --state-repo <owner>/<state> --command "<command-or-workflow>" --push`
   (or copy loop.yml/dayloop-window.yml, scripts/, tests/, examples/, tasks/,
   docs/ into the project). `--command` accepts any command/workflow
   (`--agent-command` is a deprecated alias). For an in-place init use `--out .`.
   The init writes SETUP.md and can create the private state repo.

4. Configure the code repository variables:
   LOOP_COMMAND (or AGENT_COMMAND for the bounded window), STATE_REPO,
   STATE_BRANCH (default main), STATE_PATH (default state), BLOCK_SECONDS
   (default 19800; allowed 60..19800), MAX_BLOCKS (0=unlimited, N=stop),
   ON_FAILURE (stop/continue), AGENT_MODE (resident/task; default resident),
   CHECKPOINT_SECONDS (300), AGENT_RESTARTS (2), TASK_FILE (optional). For the
   bounded window also set the duration/end_at/max_blocks inputs. Set
   STATE_REPO_TOKEN as a secret only if needed (prompt for it; never echo it).

5. Test first with no real secrets:
   - Run "Dayloop demo" (3x60s, non-AI heartbeat, state-demo branch), or
     "Dayloop unlimited example" with block_seconds=60, max_blocks=3.
   - Verify all blocks succeed, final_save_ok=true, should_chain=true until the
     last block, and block N+1's log carries block N (e.g. carried=block=N).
   - Test stop-on-failure with fail_block=1 (1-based): the first block should
     fail, the chain should stop, and the run should be red.
   - For an unlimited check, use max_blocks=0 with a short block, observe 2-3
     blocks and the next dispatch, then cancel the chain. Do not leave a long
     test running unintentionally.

6. Real run: Actions -> "Dayloop loop" -> Run (demo=false, block_index=0,
   chain=true), or dispatch via repository_dispatch. The first block runs, saves,
   and dispatches the next; unlimited by default. Stop by cancelling the newest
   run (the current block gets its grace/final save) or setting MAX_BLOCKS.
   For a bounded 24h window use "Dayloop window" with 19800/5/86400 or end_at.

7. Verify with real GitHub data: run conclusions, the block result JSON
   (status/ok/final_save_ok/should_chain/checkpoints/restarts), the state branch
   snapshot/run/block-*.json, the logs with carried=block=N, and the chain
   dispatch. Do not claim success without checking these. If something fails,
   read the error/logs and fix the command/workflow, token, state branch, or
   permissions; do not blindly retry. If a credential/2FA/repo permission is
   genuinely required and unavailable, stop and ask for exactly that; do not
   hand back a plan as if the work were done.

8. Report: what you installed/changed, the variable/secret names (never values),
   the demo/real run IDs and URLs, the block results/chain status, any limits
   (Actions minutes, overhead between blocks, not real-time, state privacy,
   trusted command), and the exact next step for the user (if any).

--- End of prompt ---
