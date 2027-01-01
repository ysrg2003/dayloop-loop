# Usage: using the day loop in another repository

This guide covers:

* **/init** — initializing/adapting a repository with `scripts/init.py`.
* **Adoption mode A** — the relay as a standalone system in a new/existing repo
  (any agent command).
* **Adoption mode B** — inside the existing `ysrg2003/hermes` repository (or any
  Hermes deployment), including the state-layout mapping.
* **Simple perpetual loop (`loop.yml`, recommended)** — the direct answer to
  "run all day": a block, a state save, and an automatic dispatch of the next
  block, chained until failure/max blocks/cancel.
* **Adoption mode A** — the relay as a standalone system in a new/existing repo
  (any agent command), using `loop.yml` or the optional bounded window.
* **Adoption mode B** — inside the existing `ysrg2003/hermes` repository (or any
  Hermes deployment), including the state-layout mapping.
* **Adoption mode C** — a non-Hermes command/script (queue worker, poller, job).
* **For AI agents** — adoption guide and a copy-paste prompt
  (`docs/AGENT-ADOPTION.md`, `prompts/adoption-prompt.md`).
* **Configuration reference, starting/stopping/recovery, and security notes.

The relay itself is only the block/state/chain machinery (plus an optional
plan for the bounded window). Your agent command does the actual work.

## Quick start (short path)

1. **No-secrets plumbing test:** Actions → **Dayloop demo** → Run workflow
   (default 3×60s). Expect three successful `Dayloop loop` runs and
   `carried=block=1` in block 2.
2. **Unlimited example:** Actions → **Dayloop unlimited example** → Run
   workflow. Defaults 5.5h blocks and `MAX_BLOCKS=0` (unlimited): it keeps
   chaining until a block fails (`ON_FAILURE=stop`), you cancel, or you set a
   max. For a quick check use `block_seconds=60`, `max_blocks=3` (verified). A
   live test with the default `max_blocks=0` ran blocks 0-2 and dispatched
   block 3 (canceled to stop the test), so there is no day/24h cap. The bounded
   24h window is `dayloop-window.yml`/section C.
3. **Real perpetual:** set `LOOP_COMMAND`, `STATE_REPO`, `STATE_BRANCH`,
   `STATE_PATH`, `BLOCK_SECONDS=19800`, `MAX_BLOCKS=0`, `ON_FAILURE=stop` (and
   `STATE_REPO_TOKEN` if the state repo is separate), then
   Actions → **Dayloop loop** → Run (`demo=false`, block 0, chain true). Stop
   by cancelling the newest run or setting `MAX_BLOCKS`.

For the bounded 24h/plan mode, use `dayloop-window.yml` (section C).

---

## 0. Simple perpetual loop (recommended, `loop.yml`)

This is the direct answer to "run all day": the workflow runs one block (default
5.5h, under the 6h job cap), saves state, and dispatches the next block with a
`repository_dispatch`. It keeps chaining until a block fails
(`ON_FAILURE=stop` by default), `MAX_BLOCKS` is reached, or you cancel it.

1. Set the code repo variables:
   * `LOOP_COMMAND` — any long-running command/workflow for one block (not just AI)
   * `STATE_REPO` — private state repo
   * `STATE_BRANCH` — default `main`
   * `STATE_PATH` — state directory to sync (default `state`)
   * `BLOCK_SECONDS` — default `19800` (5.5h; 60..19800 allowed)
   * `MAX_BLOCKS` — `0` = unlimited, or a count to stop
   * `ON_FAILURE` — `stop` (default) or `continue`
   * optional: `CHECKPOINT_SECONDS=300`, `AGENT_RESTARTS=2`,
     `AGENT_MODE=resident`, `TASK_FILE=tasks/daily.md`
2. Set secret `STATE_REPO_TOKEN` only if the state repo is separate and
   `GITHUB_TOKEN` is not enough (fine-grained PAT, Contents read/write on the
   state repo).
3. Actions → **Dayloop loop** → Run workflow (`demo=false`, `block_index=0`,
   `chain=true`). The first block runs, saves, and dispatches the next.
4. Stop by cancelling the newest chain run or setting `MAX_BLOCKS`; the current
   block gets its grace/final save. There is no cron/hidden scheduler.
5. Test first with **Dayloop demo** (stub agent, same-repo `state-demo` branch,
   no secrets; 3×60s by default). It must show three successful loop runs and
   `carried=block=1` in block 2's log.

The loop is not AI-specific: a one-shot command/workflow can be the command;
set `AGENT_MODE=task` so the block ends when it exits and the loop continues
with the next block (in the default resident mode it is restarted within the
block up to `AGENT_RESTARTS`, or wrap it in a loop). For a GitHub workflow use
`gh workflow run <workflow>` (or a `repository_dispatch`) as the command. For a bounded 24h window/plan, use
`dayloop-window.yml` (section C below).

---

## 1. Prerequisites

* A GitHub repository with Actions enabled, on a Linux runner (`ubuntu-latest`;
  the scripts use `bash`, `flock` when available, and Unix-style paths).
* A state store: a **private** git repository (recommended) or a dedicated
  branch, with at least one commit/branch. The state repo must not be the default
  branch of a public repo if it contains sensitive state.
* A fine-grained PAT (or GitHub App token) with **Contents: read and write** on
  the state repo only (Metadata: read) if the state repo is different from the
  code repo and `GITHUB_TOKEN` is not sufficient. If the state repo is the same
  repo, `GITHUB_TOKEN` works for a test.
* An agent command that runs one block (resident or task). It must be able to
  read `TASK_FILE` and write somewhere under the workspace (ideally `run/`, which
  is always synced).
* For Hermes: an installed Hermes with the model/catalog/Telegram configuration
  you want. The relay does not install or configure Hermes.

---

## 2. `/init` — initialize/adapt a repository

`scripts/init.py` is the `/init` entry point. It copies the relay into a target
directory, writes `SETUP.md` with the concrete target/state/agent values,
optionally creates the private state repo, and optionally commits/pushes.

```bash
# In place (the current repo is the relay): record setup and push
python3 scripts/init.py --out . \
  --state-repo your-user/your-state \
  --command "bash examples/heartbeat.sh" \
  --push

# Create/adapt a new repo from this one
python3 scripts/init.py --out ../my-bot \
  --owner your-user --name my-bot \
  --state-repo your-user/my-bot-state \
  --command ./run-job.sh \
  --public --create-state-repo --push

# See all options
python3 scripts/init.py --help
```

What it does:

1. Copies `.github/workflows/`, `scripts/`, `tests/`, `docs/`, `examples/`,
   `tasks/`, `README.md`, etc., excluding local state (`.state/`, `run/`),
   `__pycache__`, and the generated `SETUP.md`.
2. Writes `SETUP.md` with the target repo, visibility, state repo, default
   command/workflow, and a first-run checklist.
3. With `--create-state-repo`, creates the state repo as private with an initial
   README if it does not exist (uses `gh`; requires auth and permission).
4. With `--push`, initializes a git repo if needed, creates the GitHub repo if
   needed, and commits/pushes `main`. If an `origin` remote already exists, it
   pushes to it rather than creating a new repo.
5. It does **not** create or print secrets. Set `STATE_REPO_TOKEN` yourself
   (e.g. `gh secret set STATE_REPO_TOKEN` prompts for the value without echoing).

Notes:

* `--out .` with `--push` is an in-place init: it does not copy the tree onto
  itself, writes `SETUP.md`, and commits/pushes changes.
* If the target is non-empty and not the source, init refuses unless `--force`.
* `--public` makes the target repo public (default private). The state repo is
  always created private.
* `--source` defaults to the parent of `scripts/` (the relay root). Use it to
  initialize from a checkout of this repo.

After init, do the variable/secret setup in section 4, then run the demo
(`Actions → Dayloop demo`) before a real block.

---

## 3. Adoption mode A — standalone relay in another repository

Use this when your command/workflow is already runnable and you want the
unlimited/bounded-block orchestration without Hermes-specific setup.

### 3.1 Add the relay

Pick one:

* Copy `.github/workflows/loop.yml` (perpetual chain) and/or
  `.github/workflows/dayloop-window.yml` (bounded window),
  `dayloop-demo.yml`, `tests.yml`, `scripts/`, `tests/`, `examples/`, `tasks/`,
  and the docs into your repo, or
* run  `scripts/init.py --out . --state-repo <owner>/<state> --command "<command-or-workflow>" --push`.

Use `loop.yml` for the unlimited self-chain described in section 0; use
`dayloop-window.yml` for a fixed 24h/bounded window with the plan. Keep
`dayloop-demo.yml` and `tests.yml` if you want the smoke test/CI; they are not
required for production.

### 3.2 Create the state repo

```bash
gh repo create your-user/your-state --private --add-readme \
  --description "Durable state for the day loop"
```

The state repo needs a branch with at least one commit (`--add-readme` does that).
Do not store secrets in the code repo; the state repo must be private.

### 3.3 Configure the code repo

Repository **Variables**:

* `STATE_REPO` = `your-user/your-state`
* `AGENT_COMMAND` = the command for one block, e.g. `./run-agent.sh` (if it does
  not need per-run inputs; the supervisor passes the block environment).

Repository **Secrets**:

* `STATE_REPO_TOKEN` = fine-grained PAT with Contents read/write on
  `your-user/your-state` only (required only if the state repo is different and
  `GITHUB_TOKEN` is not enough; for the same repo you can test with
  `GITHUB_TOKEN`, but production should use a scoped token).

Set these with the GitHub UI or:

```bash
gh variable set STATE_REPO --body "your-user/your-state"
gh variable set AGENT_COMMAND --body "./run-agent.sh"
gh secret set STATE_REPO_TOKEN   # prompts for the value; never echoed
```

### 3.4 Write the agent command

The supervisor runs `bash -lc "$AGENT_COMMAND"` with the workspace as cwd and
these variables: `TASK_FILE`, `BLOCK_INDEX`, `BLOCK_START_EPOCH`,
`BLOCK_END_EPOCH`, `BLOCK_SECONDS`, `RUN_ID`, `RUN_DIR`, `WORKSPACE`,
`STATE_DIR`, `AGENT_MODE`. `run/` is always synced; add more state with
`state_items` (and `state_prefix` if the items are under a subdirectory).

Minimal example (`run-agent.sh`):

```bash
#!/usr/bin/env bash
set -euo pipefail
mkdir -p "$RUN_DIR"
echo "block=$BLOCK_INDEX run=$RUN_ID start=$BLOCK_START_EPOCH end=$BLOCK_END_EPOCH" >> "$RUN_DIR/agent.log"
# Do bounded, idempotent work here.  Exit 0 on success, non-zero on failure.
# Example: process a queue, write a report, call a CLI with "$TASK_FILE".
exit 0
```

Use `agent_mode=task` for a one-shot command that should exit when done (the
block ends early and the next block starts at its scheduled slot), or
`resident` for a long-lived worker/gateway that should run until the slot ends.
In resident mode, an unexpected clean exit is treated as a crash and restarted
up to `agent_restarts`.

### 3.5 First short run (dry run)

**Actions → Dayloop relay → Run workflow** with:

| Input | Value | Why |
| --- | --- | --- |
| `agent_command` | your command (or leave empty if `AGENT_COMMAND` is set) | test the exact command |
| `agent_mode` | `resident` or `task` | match the agent |
| `block_seconds` | `120` | short block |
| `duration_seconds` | `300` | tiny window |
| `max_blocks` | `3` | enough for the window |
| `on_failure` | `stop` | see failures stop the relay |
| `state_repo` / `state_branch` | your state repo / `main` | or rely on variables |

Check: the plan table, the block result (`status=budget` or
`agent_completed`, `final_save_ok=true`), the state repo commit/snapshot, and the
next run in the chain. If `max_blocks` cannot cover the window, the run fails at
plan resolution with "uncovered" — fix the count before going longer.

### 3.6 A 24h window

For a 24h window from the start time:

* `block_seconds=19800`, `duration_seconds=86400`, `max_blocks=5`.
* Or pass `end_at=2027-01-02T00:00:00Z` (ISO-8601, any offset) instead of
  `duration_seconds`; the plan ends at that time.
* The default plan is 4×5.5h + a 2h final block. The relay stops after block 4;
  it does not chain past the plan.
* To run every day, start a new window daily (manual/calendar/external
  dispatcher) with the desired start/end. The relay does not self-start; see
  section 3.8.

### 3.7 Monitor, stop, recover

* Monitor: the job summary has the plan and the block result; the state repo has
  `run/block-<i>.json`, `heartbeat.json`, `supervisor.log`, and agent logs.
* Stop: cancel the running workflow (UI or `gh run cancel <run-id>`). The last
  checkpoint is durable; the current block may lose only the work since the last
  checkpoint. For a planned stop, let the block finish or cancel and accept the
  last checkpoint. The plan/chain stops after the current run.
* Resume/fix: fix the cause, then start a new window (or dispatch a single block
  manually with the same run start/end/block index if you know them from the
  summary/logs). The state is restored before the block, so the agent resumes
  from the checkpoint. Make the agent idempotent: a block can be restarted or a
  checkpoint can be stale.
* A failed block with `on_failure=stop` fails the run and does not chain. With
  `on_failure=continue`, it chains but marks the current run's outcome/warning;
  watch the summary and the state repo.

### 3.8 Starting a window (manual vs cron)

The relay is a chain, not a scheduler: the first block must be dispatched (manual
`workflow_dispatch` or an external `repository_dispatch`). Options:

1. **Manual/calendar**: start it when you want the window; simplest and most
   predictable. For a daily 24h window, a human or an external scheduler starts
   each day.
2. **Cron starter (best-effort)**: a separate scheduled workflow can dispatch
   the first block. GitHub cron can be late (often 10–30+ minutes at the top of
   the hour) and scheduled workflows can be disabled after 60 days of inactivity.
   Use a concurrency group and check for an active run to avoid duplicates; treat
   the start time as approximate. The relay's own plan keeps the window bounds
   once started. Example skeleton (add only if you want a cron start):

```yaml
name: Start day window
on:
  schedule:
    - cron: "0 3 * * *"   # 03:00 UTC, best effort
  workflow_dispatch:
permissions:
  contents: read
  actions: write
jobs:
  start:
    runs-on: ubuntu-latest
    steps:
      - name: Dispatch first block if no relay is active
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          set -euo pipefail
          ACTIVE=$(gh run list --workflow=dayloop.yml --limit 20 \
            --json status,displayTitle \
            --jq '[.[] | select(.status=="in_progress" or .status=="queued")] | length')
          if [ "$ACTIVE" -gt 0 ]; then
            echo "relay active/queued; not starting a duplicate"
            exit 0
          fi
          START=$(date +%s)
          END=$((START + 86400))
          gh api "repos/${{ github.repository }}/dispatches" --method POST \
            -f event_type=dayloop \
            -f client_payload[block_index]=0 \
            -f client_payload[run_start_epoch]=$START \
            -f client_payload[end_at]=$(date -u -d "@$END" +%Y-%m-%dT%H:%M:%SZ) \
            -f client_payload[block_seconds]=19800 \
            -f client_payload[max_blocks]=5 \
            -f client_payload[chain]=true \
            -f client_payload[agent_command]="$AGENT_COMMAND" \
            -f client_payload[state_repo]="$STATE_REPO"
```

(Store `AGENT_COMMAND`/`STATE_REPO` as repository variables; the snippet assumes
them in the environment. The starter does not restore state or prepare anything;
it only dispatches the first block. The first block runs the full relay setup.)

The original repo uses cron only for the free-model catalog and a monthly
keepalive, not for the gateway. If you use a cron starter, keep that distinction.

---

## 4. Adoption mode B — inside the existing `ysrg2003/hermes` repo

The original repo runs the Hermes Telegram gateway as a 5.5h block, restores
flat state (`config.yaml state.db sessions skills memory memories auth.json vault
.env browser-profile`) from the private `ysrg2003/hermes-state` repo, saves every
5 minutes, and optionally chains the next 5.5h block with no end/max bounds. This
mode adds the bounded plan/supervisor around that gateway.

### 4.1 Recommended: a clean relay with a new state repo

1. **Add the relay files** to `ysrg2003/hermes` (or a new wrapper repo that
   checks out `ysrg2003/hermes` and the relay). Init/copy as in mode A. Keep the
   original `free_models.yml`, `keepalive.yml`, and manual preflight/login
   workflows if you use them; they are separate from the relay.
2. **Create a new private state repo** for the relay, e.g.
   `your-user/hermes-state-loop` (do not point the relay at the old
   `hermes-state` unless you intend to share/rewrite it). The new snapshot layout
   stores the Hermes home under a prefix, e.g. `snapshot/.hermes/...`.
3. **Set the relay inputs/variables**:
   * `agent_command` = the command that runs the Hermes gateway for a block, e.g.
     `hermes gateway run --accept-hooks --external-supervisor`.
   * `agent_mode` = `resident` (the gateway should run until the slot ends).
   * `state_prefix` = `.hermes`
   * `state_items` = the flat Hermes state items, one per line:
     `config.yaml`, `state.db`, `sessions`, `skills`, `memory`, `memories`,
     `auth.json`, `vault`, `.env` (add `browser-profile` only if you need browser
     persistence and accept larger/frequent checkpoints; the original includes it
     only in the final save).
   * `state_repo` = the new private state repo; `state_branch` = `main` (or a
     dedicated branch).
   * `checkpoint_seconds` = `300` (or less for faster recovery, at the cost of
     more/saves); `agent_restarts` = `2` or `3`; `on_failure` = `stop`.
4. **Prepare the Hermes environment.** The relay does not install Hermes, apply
   the original patches, enable Telegram toolsets, configure the model/catalog,
   or configure Telegram. Your `agent_command` must either assume the image/
   workspace already has them, or be a script that performs the preparation and
   then execs the gateway. Skeleton (copy the original workflow's prepare steps,
   replacing the state restore with the relay's restore and the gateway run with
   `exec hermes gateway run ...`):

```bash
#!/usr/bin/env bash
set -euo pipefail
# The relay already restored $STATE_DIR/snapshot/.hermes into $WORKSPACE/.hermes
# and checked out the repo.  Apply the pinned install/patches/tools/catalog steps
# from the original workflow here (idempotently), then:
exec hermes gateway run --accept-hooks --external-supervisor
```

   If you prefer not to duplicate the original prepare logic, keep the original
   workflow's prepare job/steps and have the relay call a script you extract from
   them; do not run two gateway processes against the same Telegram bot/state at
   once. The original `scripts/run_agent.py` legacy runner is not part of this;
   the active gateway is `hermes gateway run`.
5. **Telegram/model config**: the original writes `ALLOWED_CHAT_ID` to Hermes'
   `TELEGRAM_ALLOWED_USERS` and selects a free model. The relay does not. Either
   keep that configuration in the restored Hermes config/state (and re-apply it
   in the prepare script), or set it in the agent command/prepare step. Ensure
   `TELEGRAM_BOT_TOKEN` and the state token are available to the gateway as the
   original workflow did; the relay passes the job environment to the agent.
6. **First short run**: `block_seconds=300`, `max_blocks=2`,
   `duration_seconds=600`, `on_failure=stop`, `agent_mode=resident`. Check that
   the gateway starts, the state snapshot contains `.hermes/...`, and the next
   block restores it. Then move to 5.5h/5 blocks for 24h.
7. **Old state migration (optional)**: the old `hermes-state` repo has flat
   files. The new snapshot stores them under `.hermes/`. To reuse the old state:
   clone the old repo, move its contents into a `.hermes/` directory, commit that
   to the new state repo (or copy once), and let the relay use the prefix. Do not
   run the old and new workflows against the same bot token/state simultaneously.

### 4.2 What changes vs the original

| Original | With the relay |
| --- | --- |
| Manual dispatch or chained 5.5h block, no end/max | Explicit 24h plan (5 blocks by default) and stop at the end |
| Chain condition `success() && chain` with fixed 19800/true | Chain only if the block result says `should_chain` and `chain=true`; failure policy explicit |
| Save every 5m + final with browser profile | Checkpoints every N + final; state prefix maps `.hermes`; add browser items only if needed |
| Hermes install/patches/tools/catalog/Telegram in the workflow | Your `agent_command`/prepare script must supply them (or keep them in a separate prepare step that the relay calls) |
| `pin_model` lost in chains | Pass the pin in the chain payload/adapter if needed (the relay carries `agent_command`, not Hermes-specific inputs; extend the payload for your needs) |
| No behind-schedule handling | `behind_schedule` stops instead of catching up |
| Manual start | Manual/external start; optional best-effort cron starter |

### 4.3 Do not run two runtimes

One Telegram bot token = one consumer. Do not run the original `hermes.yml` and
the relay gateway against the same token/state at the same time. Choose one
runtime (or use separate bot tokens/state). The legacy polling runner is a
different runtime and must not share a token/state with the gateway.

---

## 5. Adoption mode C — non-Hermes command/script

Use the relay for any bounded recurring work:

* `agent_mode=task`: a one-shot script/CLI that exits 0 on success (the block
  ends early; the next block starts at its scheduled slot). Good for batch jobs,
  queue drains, reports, or a cron-like task that should not run forever.
* `agent_mode=resident`: a long-lived worker/poller that should stay up for the
  slot (the block ends at the slot and the next block starts a new runner). Good
  for a gateway or a service that must be restarted on a schedule.
* State: set `state_items` to the directories/files the next run needs
  (queues, cursors, caches, databases). `run` is always included. If they live
  under a subdirectory, set `state_prefix` to that directory.
* Keep the work idempotent and bounded: the block can be restarted, a checkpoint
  can be stale, and the agent may be killed at the deadline. Do not assume a
  clean final run.
* For a scheduled non-Hermes job, you can also use the relay's `task` mode with a
  short block, or a normal cron workflow; the relay is most useful when you need
  state durability, restarts, and a bounded multi-hour window across runners.

Example: a queue worker that exits when idle (task mode):

```bash
#!/usr/bin/env bash
set -euo pipefail
# Claim and process until the queue is empty or a time budget is reached.
python3 ./worker.py --once --state "$WORKSPACE/run/worker-state.json"
```

---

## 6. Configuration reference

### Inputs (`workflow_dispatch`/dispatch payload)

| Input | Default | Meaning |
| --- | --- | --- |
| `demo` | `false` | Use the built-in demo agent (no secrets/model) |
| `agent_command` | empty / `vars.AGENT_COMMAND` | Shell command for one agent; required unless demo |
| `task_file` | `tasks/daily.md` | Exposed to the agent as `TASK_FILE` |
| `agent_mode` | `resident` | `resident` = run to slot end; `task` = exit when the agent exits |
| `block_seconds` | `19800` | Block length; max 19800 (5.5h) |
| `duration_seconds` | `86400` | Total window when `end_at` is empty |
| `end_at` | empty | ISO-8601 run end; overrides duration |
| `max_blocks` | `5` | Plan maximum; must cover the window or the run fails |
| `block_index` | `0` | Block to run (0-based); chained blocks pass the next |
| `run_start_epoch` | `0` | Run start; 0 = now (first block) |
| `chain` | `true` | Dispatch the next block when `should_chain` |
| `checkpoint_seconds` | `300` | Periodic state save interval; 0 disables periodic |
| `agent_restarts` | `2` | Agent restarts per block |
| `on_failure` | `stop` | `stop` = fail/no chain; `continue` = chain and mark |
| `demo_fail_block` | `0` | Demo only: fail this block index |
| `state_repo` | empty / `vars.STATE_REPO` | State repo (`owner/name`) |
| `state_branch` | `main` | State branch |
| `state_prefix` | empty | Prefix for `state_items` (e.g. `.hermes`) |
| `state_items` | empty | Extra state items (newline/space separated); `run` always included |

### Repository variables

* `STATE_REPO` — default state repo when the input/payload is empty.
* `AGENT_COMMAND` — default agent command when the input/payload is empty.

### Secrets

* `STATE_REPO_TOKEN` — PAT/token with Contents read/write on the state repo
  (needed when the state repo is different and `GITHUB_TOKEN` is not enough).
  Scope it to that repo only. The demo needs no secret (same repo/`GITHUB_TOKEN`).

### Environment passed to the agent

`TASK_FILE`, `BLOCK_INDEX`, `BLOCK_START_EPOCH`, `BLOCK_END_EPOCH`,
`BLOCK_SECONDS`, `RUN_ID`, `RUN_DIR`, `WORKSPACE`, `STATE_DIR`, `AGENT_MODE`,
plus the job environment (including `STATE_REPO_TOKEN`/`GITHUB_TOKEN` by
design). Do not assume the workspace is clean beyond the restored state; the
runner is fresh except for the checkout/restore.

---

## 7. Troubleshooting and recovery shortcuts

See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for detailed symptoms. Quick
checks:

* Plan fails with "uncovered": increase `max_blocks` or reduce
  `block_seconds`; the relay refuses to drop time.
* "STATE_REPO is empty": set the variable or pass `state_repo`.
* "Remote branch not found": create the state branch/initial commit, or check
  `state_branch`.
* Checkout/token failure: verify the PAT's repo scope and Contents read/write;
  for the same repo, `GITHUB_TOKEN` is used when the secret is unset.
* No `should_chain`: the block was last, behind schedule, failed with `stop`, or
  `chain=false`; read the block result/summary.
* Block `missed` vs `behind_schedule`: slightly late but within grace chains;
  far behind stops to avoid a catch-up burst.
* Final save failed: check disk/git auth/state repo size; the block does not
  chain by default.
* Public repo logs: don't print secrets/sensitive output; use a private repo.

---

## 8. Security checklist

* State repo private; token scoped to it; fine-grained PAT with minimal rights.
* Code repo private if Actions logs/agent output are sensitive; public repos
  expose logs.
* Agent command/plugins trusted; they inherit the state token. Don't expose
  credentials to untrusted model/tool content.
* No secrets in this repo's files/commits; use Actions secrets or the agent's
  secure storage.
* Keep the demo branch separate from real state; it is in the code repo and may
  be public.
* Review what the agent writes to `run/`/state; it may contain prompts/outputs.
