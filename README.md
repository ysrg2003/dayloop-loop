# Dayloop — an unlimited self-chaining relay for GitHub Actions

Dayloop runs a long-lived agent/workflow across a day (or any window) as a chain
of short blocks on disposable GitHub-hosted runners. Each block is time-boxed
(at most 5.5h), checkpoints its state to a git-backed state repo, and dispatches
the next block with `repository_dispatch`. By default it is **unlimited**
(`MAX_BLOCKS=0`): it keeps chaining until a block fails (`ON_FAILURE=stop`), you
cancel it, or you set an explicit max. A bounded 24h/window plan is available
with `dayloop-window.yml` when you need a fixed end. The 5.5h block cap is a
GitHub job cap, not a 24h cap.

> **Origin.** This extracts the durable-block idea from
> [ysrg2003/hermes](https://github.com/ysrg2003/hermes). That repository runs a
> Hermes Telegram gateway as a 5.5h block on an Actions runner, restores its
> private state repo, saves state every 5 minutes, and can dispatch another
> block. It does **not** schedule the gateway: the workflow starts on manual
> dispatch or a chained dispatch, and the daily cron jobs only refresh the
> free-model catalog and a monthly keepalive. Its chain condition has no end
> time and no max block count, so with chaining enabled it can continue until
> a failure. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) Part 1 for the
> full extraction.

## Why a relay instead of one long job

* A GitHub job is a disposable VM and is capped (the original uses 6h; this
  relay caps blocks at 5.5h) — a single 24h process does not fit.
* Scheduled workflows can be delayed (often 10–30+ minutes at the top of the
  hour) and can be disabled after 60 days without repository activity; cron is
  not a reliable supervisor for a gateway.
* State (sessions, memory, auth, vault, logs, optionally a browser profile) must
  survive between VMs, so it lives in a private git-backed state repo.
* A chain needs a stop condition. By default the loop is open-ended
  (`MAX_BLOCKS=0`) and stops when a block fails (`ON_FAILURE=stop`), you cancel,
  or you set an explicit max. The optional bounded window uses a finite plan
  (`start`, `end`, `block_seconds`, `max_blocks`) and stops when the plan is
  exhausted, when the block is behind schedule, or when a failure policy says
  stop.

## What it is / is not

| Is | Is not |
| --- | --- |
| A reusable orchestration pattern for long windows on Actions | A daemon or always-on server |
| A supervisor: restarts, checkpoints, graceful stop, final save | A model provider or an agent implementation |
| A chain of blocks, unlimited by default (`MAX_BLOCKS=0`), with a failure policy and an optional finite plan | A replacement for a persistent VM/systemd if you need instant 24/7 responses |
| A demo stub and tests that prove the plumbing | A guarantee that GitHub Actions will run on time |

For guaranteed instant, always-on messaging, use a small always-on VM/container
running Hermes under systemd (or Hermes Cloud) and keep this repo as the deploy
source. GitHub Actions is an on-demand execution environment.

## Any command/workflow, not just an AI agent

The loop is a runner, not an AI runtime. `LOOP_COMMAND` (or the demo command in
the example) can be:

* a long-running shell script/service (the repo's `examples/heartbeat.sh` is a
  non-AI example);
* a one-shot command/workflow — set `AGENT_MODE=task` so the block ends when
  it exits and the loop continues with the next block; in the default resident
  mode it would be restarted within the block up to `AGENT_RESTARTS`, or wrap
  it in a loop;
* a GitHub workflow: use `gh workflow run <workflow>` (or
  `gh api repos/<owner>/<repo>/dispatches -f event_type=...`) as the command;
  each block triggers it and the loop continues.

The unlimited example defaults to the non-AI heartbeat. Hermes/AI is only one
use case. `/init --command` accepts any command/workflow.

## For AI agents (adopting this in a project)

If you are an AI agent asked to use this system in a project, read
[docs/AGENT-ADOPTION.md](docs/AGENT-ADOPTION.md) and the copy-paste prompt in
[prompts/adoption-prompt.md](prompts/adoption-prompt.md). The prompt tells the
agent to inspect the project, choose unlimited loop vs bounded 24h window,
resident vs task, install with `init.py --command`, configure variables/secret,
test with the demo/short unlimited run, verify real GitHub runs/state, and stop
only for a genuine credential/2FA/permission blocker. Do not claim success
without checking the runs and block results. Routine setup can be done
autonomously; a missing credential/permission is the one thing to stop and ask
for.

## Quick start (short path)

1. **No-secrets plumbing test:** Actions → **Dayloop demo** → Run workflow.
   Default 3 blocks × 60s. Expect three successful `Dayloop loop` runs and
   `carried=block=1` in block 2's log.
2. **Unlimited example:** Actions → **Dayloop unlimited example** → Run
   workflow. Defaults: 5.5h blocks and `MAX_BLOCKS=0` (unlimited) — it keeps
   chaining until a block fails (`ON_FAILURE=stop`), you cancel, or you set a
   max. For a quick check use `block_seconds=60`, `max_blocks=3` (verified:
   three successful loop runs, final saves ok, block 2 carries block 1). With
   the default `max_blocks=0`, a live test ran blocks 0-2 successfully and
   dispatched block 3 (then canceled to stop the test), confirming there is no
   24h/day cap. The example's default command is the non-AI heartbeat; set
   `LOOP_COMMAND` (or the loop's non-demo mode) for your command/workflow.
   The bounded 24h window is the optional `dayloop-window.yml`/section C.
3. **Real perpetual run:** set the repo variables (`LOOP_COMMAND`, `STATE_REPO`,
   `STATE_BRANCH`, `STATE_PATH`, `BLOCK_SECONDS=19800`, `MAX_BLOCKS=0`,
   `ON_FAILURE=stop`), add   `STATE_REPO_TOKEN` only if the state repo is
   separate, then Actions → **Dayloop loop** → Run (`demo=false`,
   `block_index=0`, `chain=true`). `LOOP_COMMAND` can be any command/workflow
   (not just AI). Stop by cancelling the newest run or setting `MAX_BLOCKS`.

Details, adoption in another repo, and troubleshooting are below (and in
`docs/USAGE.md` / `docs/TROUBLESHOOTING.md`).

## Detailed setup

### A. Demo with no secrets (about 5 minutes)

1. Push this repo (or use your fork) and enable Actions.
2. Open **Actions → Dayloop demo (chained blocks) → Run workflow**.
   Defaults: 3 blocks × 60s. The demo creates a `state-demo` branch in this
   repo and dispatches a `loop` run; that run dispatches the next, and so on.
3. Watch the **Dayloop loop** runs in the chain. The last block's summary shows
   `status=budget`, the final save, and the block result. The `state-demo`
   branch contains `snapshot/run/block-*.json` and logs; block 2's log should
   contain `carried=block=1`, proving the next block saw the previous block's
   state.
4. To test stop-on-failure, run again with `fail_block=1`: the first block should fail,
   the relay should stop (no block 2), and the job should be red.

The demo uses the same repo's `state-demo` branch and `GITHUB_TOKEN`; it contains
only demo logs. Do not use that branch for real data.

### B. Perpetual self-chain (recommended, `loop.yml`)

This is the simple version of what you asked for: one job runs one block
(default 5.5h, under the 6h job cap), saves state, and dispatches the next
block with a `repository_dispatch`. The chain keeps going until a block fails
(default `ON_FAILURE=stop`), `MAX_BLOCKS` is reached, or you cancel it. It is
started by a manual dispatch or an external dispatcher; it does not self-start
from cron. The first block must be dispatched (or the chain started) at least
once.

1. Create a **private** state repo (e.g. `you/your-state`) with at least one
   commit, or use the demo's same-repo `state-demo` branch for a test. Do not
   use the default branch of a public code repo for sensitive state.
2. In the code repo, set repository variables:
   * `LOOP_COMMAND` = the command/workflow for one block (any command/workflow,
     not just AI): e.g. `bash examples/heartbeat.sh` (non-AI), a long-running
     service/script, or `gh workflow run <workflow>` for a workflow. It should
     stay resident until the block budget ends; for a one-shot command/workflow
     set `AGENT_MODE=task` so the block ends when it exits (resident mode
     restarts it within the block up to `AGENT_RESTARTS`, or wrap it in a loop).
   * `STATE_REPO` = `you/your-state`
   * `STATE_BRANCH` = state branch (default `main`)
   * `STATE_PATH` = state directory in the workspace to sync (default `state`)
   * `BLOCK_SECONDS` = `19800` (5.5h; allowed range 60..19800)
   * `MAX_BLOCKS` = `0` for unlimited, or a number to stop after that many blocks
   * `ON_FAILURE` = `stop` (default) or `continue`
   * optional: `CHECKPOINT_SECONDS=300`, `AGENT_RESTARTS=2`,
     `AGENT_MODE=resident`, `TASK_FILE=tasks/daily.md`
3. Set secret `STATE_REPO_TOKEN` = a fine-grained PAT with **Contents: read and
   write only on the state repo** (and Metadata: read), if the state repo is
   separate. If it is the same repo, `GITHUB_TOKEN` works for a test, but a
   scoped token is better for production.
4. Actions → **Dayloop loop** → Run workflow with `demo=false`,
   `block_index=0`, `chain=true`. The first block runs, saves, and dispatches
   block 1, and so on. Each block's summary shows status, final save,
   checkpoints, restarts, and whether it should chain.
5. To stop: cancel the newest run in the chain (the current block is allowed to
   finish its grace/save), or set `MAX_BLOCKS` and start a fresh chain. There
   is no hidden scheduler: the chain is the scheduler.

The demo (`dayloop-demo.yml`) is the self-contained test of this path: stub
agent, the same repo's `state-demo` branch, no secrets. Run **Actions →
Dayloop demo → Run workflow** with 3 blocks × 60s (default); the three
`Dayloop loop` runs should succeed and block 2 should log `carried=block=1`.

### C. Optional bounded window (`dayloop-window.yml`)

Use this only when you want a fixed window/plan (for example a 24h window with
a final short block) instead of an unlimited self-chain. It uses the same
supervisor/state sync plus `scripts/plan.py` to validate the window and blocks.

1. Create a **private** state repo as in B.
2. Set `STATE_REPO`, `AGENT_COMMAND` (the command for one block; the bounded
   workflow uses `AGENT_COMMAND` while the perpetual loop uses `LOOP_COMMAND`),
   and secret `STATE_REPO_TOKEN` as in B.
3. Dry run: **Actions → Dayloop window → Run workflow** with
   `block_seconds=120`, `max_blocks=2`, `duration_seconds=300`,
   `on_failure=stop`. Check the plan, the block result, and the state repo.
4. Real window: `block_seconds=19800`, `max_blocks=5`, `duration_seconds=86400`
   (24h), or pass `end_at`.
5. Start it with a manual dispatch or an external dispatcher; it does not
   self-start from cron. See [docs/USAGE.md](docs/USAGE.md#starting-a-window)
   for the options and caveats.

The block command (`AGENT_COMMAND` in the bounded workflow, `LOOP_COMMAND` in
the loop) receives these environment variables: `TASK_FILE`,
`BLOCK_INDEX`, `BLOCK_START_EPOCH`, `BLOCK_END_EPOCH`, `BLOCK_SECONDS`,
`RUN_ID`, `RUN_DIR`, `WORKSPACE`, `STATE_DIR`, `AGENT_MODE`. For Hermes, a
typical command is:

```bash
hermes gateway run --accept-hooks --external-supervisor
```

The relay does not install Hermes, configure a model, or prepare tools; those
are part of your agent/environment setup. See
[docs/USAGE.md](docs/USAGE.md#adoption-mode-b--inside-the-existing-hermes-repo)
for adopting this inside `ysrg2003/hermes`.

## Optional bounded window: the 24h plan

This section describes `dayloop-window.yml`; the perpetual loop in B does not
use a fixed window. With `block_seconds=19800` (5.5h),
`duration_seconds=86400`, `max_blocks=5`:

| Block | Start offset | Duration | End offset |
| --- | ---: | ---: | ---: |
| 0 | 0 | 5.5h | 5.5h |
| 1 | 5.5h | 5.5h | 11h |
| 2 | 11h | 5.5h | 16.5h |
| 3 | 16.5h | 5.5h | 22h |
| 4 | 22h | 2h | 24h |

The plan is deterministic: `scripts/plan.py` refuses a configuration whose
`max_blocks` cannot cover the window (exit 3, "uncovered") instead of silently
dropping the last hours. The last block is shortened, and a tiny tail is
absorbed into the previous block rather than creating a 30-second block.

Timing budget: the job timeout is 360 minutes; the block cap is 19800s (330m),
leaving 30m for checkout/setup, the final state save, the summary and the chain
dispatch. Keep setup well under that margin, or the block will start late (the
supervisor runs to the block's wall-clock end, not a full extra duration).

## How it works (short)

1. **Resolve** the run identity and the deterministic block plan. The first
   block uses the supplied/dispatch time as the run start; chained blocks carry
   the same run start and end.
2. **Restore** the state snapshot from the state repo into the workspace.
3. **Run the block**: the supervisor starts `AGENT_COMMAND` (resident mode runs
   until the slot ends; task mode stops when the agent exits 0), restarts a
   crashed agent with backoff up to `AGENT_RESTARTS`, checkpoints every
   `CHECKPOINT_SECONDS` (default 300), writes a heartbeat, and on the block
   deadline stops the agent gracefully (SIGTERM, then kill after 30s) and does
   a final state save.
4. **Report**: a machine-readable `run/block-<i>.json` and a job summary with
   status, agent exit, restarts, checkpoints, final-save result and
   `should_chain`.
5. **Chain or stop**: on success (and when the plan has a next block), dispatch
   the next block with the same run start/end and `block_index+1`. On failure
   with `on_failure=stop`, the job fails and no next block is dispatched.
   `on_failure=continue` chains but marks the current run failed/warning and
   records the failure in the block result.

Exit codes from the supervisor: `0` block completed (budget, clean task exit,
or a missed slot that should chain), `3` agent failed after restarts,
`4` state checkpoint/final save failed, `5` invalid configuration/internal
error. A block that is far behind schedule stops instead of catching up with a
burst of fast blocks.

## Using it in another repository

Short version: copy the relay (or run `scripts/init.py`), set `STATE_REPO` and
`LOOP_COMMAND` (or `AGENT_COMMAND` for the bounded window), add the state token
if needed, run a short dry run, then an unlimited/short run (or the optional
24h window). Full instructions, including adoption inside the existing Hermes
repo and a non-Hermes repo, are in [docs/USAGE.md](docs/USAGE.md).

For a non-Hermes repo, `AGENT_COMMAND` can be any command (a script, a CLI, a
queue worker). Use `agent_mode=task` if the command is a one-shot task and should
exit when done; use `resident` for a long-lived worker/gateway. State items are
whatever the agent needs; `run` is always included, and `state_prefix` can map
a directory such as `.hermes`.

## Configuration

Main `workflow_dispatch` inputs (chained blocks carry them automatically):
`demo`, `agent_command`, `task_file`, `agent_mode`, `block_seconds`,
`duration_seconds`, `end_at`, `max_blocks`, `block_index`, `run_start_epoch`,
`chain`, `checkpoint_seconds`, `agent_restarts`, `on_failure`,
`demo_fail_block`, `state_repo`, `state_branch`, `state_prefix`, `state_items`.

Repository variables: `STATE_REPO`, plus `LOOP_COMMAND` for the perpetual loop
or `AGENT_COMMAND` for the bounded window (defaults used when the input/payload
is empty). `MAX_BLOCKS=0` is the default for an unlimited chain.
Secrets: `STATE_REPO_TOKEN` (only needed when the state repo is different and
`GITHUB_TOKEN` is not sufficient). The demo needs no secrets.

The workflow does not put secrets in this repo's files. The state repo must be
private if it contains sessions, logs, `.env`, a vault, or a browser profile.
Note: if the **code** repo is public, GitHub Actions logs are visible to anyone
with read access; do not print sensitive agent output there, or make the code
repo private.

## Tests and verification

* `python3 -m unittest discover -s tests -v` — 12 tests: plan math (24h/5.5h/5,
  uncovered windows, tail absorption, invalid input), state save/restore with
  and without a prefix, supervisor budget/checkpoint/restore across two blocks,
  agent failure stop, and task-mode early completion.
* `.github/workflows/tests.yml` runs the syntax checks and unit tests on
  push/PR.
* The demo workflow is the integration test: three chained blocks, state
  restore between blocks, and a `fail_block` mode for stop-on-failure.

**Verified with a real GitHub Actions chain (3 blocks × 60s, stub agent):**
three `Dayloop loop` runs succeeded in sequence (`53099365719`,
`53099516442`, `53099631866`), each `status=budget`, `ok=true`,
`final_save_ok=true`, with `should_chain=true` for blocks 0 and 1 and `false`
for block 2. The state branch contained block 2's log with
`carried=block=1`. The unit suite passes 12 tests.

**Unlimited default (no 24h/day cap):** with `MAX_BLOCKS=0`, a live test ran
blocks 0-2 successfully and dispatched block 3 (then canceled to stop the
test), confirming the chain has no 24h/day limit. The demo and the unlimited
example use the same supervisor/state sync.

## Limitations / honest caveats

* GitHub Actions minutes and quotas apply; public repos get free minutes, private
  repos consume plan quotas. Each block is a full job (checkout, install, restore,
  run, save, dispatch).
* The relay is not a real-time service: between blocks there is dispatch/setup
  overhead, and the runner is a new VM. A resident agent is responsive only while
  its block's runner is alive.
* GitHub cron can be delayed and scheduled workflows can be disabled after 60
  days of inactivity. If you add a cron "starter", treat it as a best-effort
  trigger, not a guarantee. The relay itself is a manual/dispatched chain.
* State sync is git-based: large items (a browser profile, big session logs)
  make checkpoints slow and the state repo large. Keep periodic items small; add
  large items only when needed.
* The agent command is trusted code and inherits the job environment (including
  `STATE_REPO_TOKEN`) by design. Do not feed it untrusted content that can
  exfiltrate credentials, and scope the state token tightly.
* A failed final save is treated as a block failure (exit 4) so the relay does
  not continue on stale state. A failed checkpoint twice also stops the block.
* This is a pattern, not a hosted service; you are responsible for the state
  repo's privacy, the token's scope, and the agent's own safety policies.

## Repository layout

```
.github/workflows/loop.yml             perpetual self-chain (manual dispatch + dispatch)
.github/workflows/example-unlimited.yml unlimited example (5.5h blocks, MAX_BLOCKS=0, stub agent, state-demo)
.github/workflows/dayloop-window.yml   optional bounded window with a deterministic plan
.github/workflows/dayloop-demo.yml     starts a short chained loop demo (no secrets)
.github/workflows/tests.yml            unit tests / syntax checks
scripts/plan.py                        deterministic block plan + validation
scripts/dayloop_supervisor.py          per-block supervisor (restarts/checkpoints/result)
scripts/state_sync.sh                  state restore/save with lock, prefix, push
scripts/init.py                        the /init scaffolder/initializer
scripts/run_agent_turn.sh              example agent entry point (fails until configured)
examples/heartbeat.sh                  generic non-AI resident command used by the example
examples/demo_agent.sh                 agent-shaped stub used by the short demo/tests
tasks/daily.md                         example task file exposed as TASK_FILE
tests/                                 unit/integration tests
docs/AGENT-ADOPTION.md                 adoption guide/copy-paste prompt for AI agents
docs/ARCHITECTURE.md                   extracted original + new design
docs/USAGE.md                          adoption in another repo / /init
prompts/adoption-prompt.md             standalone prompt to give an AI agent
docs/TROUBLESHOOTING.md                common failures
```

## Docs

* [Architecture and the extracted original](docs/ARCHITECTURE.md)
* [Usage in another repository](docs/USAGE.md)
* [Troubleshooting](docs/TROUBLESHOOTING.md)
