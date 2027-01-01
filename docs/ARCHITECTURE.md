# Architecture: the extracted original and the new unlimited relay (optional 24h window)

This document has two parts:

* **Part 1** extracts how `ysrg2003/hermes` actually runs, especially
  `.github/workflows/hermes.yml`, `scripts/gateway_loop.py` and
  `scripts/save_hermes_state.sh`, and identifies what is missing for a bounded
  day-long run.
* **Part 2** describes this repository's relay: an unlimited-by-default
  self-chain (`MAX_BLOCKS=0`) with an optional bounded window, plus the plan,
  supervisor, state sync, workflow, failure policy, timing, and trust boundaries.

---

# Part 1 — What `ysrg2003/hermes` does

## 1.1 Entry points and schedule

The active runtime is `.github/workflows/hermes.yml` (name: **Hermes Agent**).
It triggers on:

* `workflow_dispatch` (manual **Run workflow**), with inputs `reason`,
  `max_seconds` (default `19800`), `chain` (default `false`), `pin_model`,
  `state_save_seconds` (default `300`);
* `repository_dispatch` with type `hermes-agent`, whose client payload supplies
  `max_seconds` and `chain`.

There is **no `schedule:` trigger** for the gateway. The other scheduled
workflows are:

* `free_models.yml` — daily at `0 3 * * *` (03:00 UTC), plus manual: runs
  offline tests, refreshes `free-models.json`/`free-model-catalog.md` and
  publishes them. It does not run the gateway.
* `keepalive.yml` — monthly on `0 4 1 * *` (04:00 UTC on the 1st), plus manual:
  commits `heartbeat.txt` to prevent GitHub disabling a scheduled workflow for
  inactivity. It does not run the gateway.

So the gateway is **started by a human or by a chain**, not by cron. The README
is explicit: "A manually dispatched workflow (or a chained `repository_dispatch`)
starts a gateway block." GitHub cron is used for catalog refresh/keepalive, not
to poll Telegram. Cron delays and the 60-day disable are real limitations.

## 1.2 The active run sequence

Job `verify-telegram` (fast): sanitizes `TELEGRAM_BOT_TOKEN` (strips whitespace
/ quotes), writes it to `$GITHUB_ENV`, and calls `getMe` to check the bot.

Job `run` (`timeout-minutes: 360`, i.e. 6h), in order:

1. **Checkout public repo** (`actions/checkout` pinned to a commit,
   `fetch-depth: 1`).
2. **Checkout private state repo** `ysrg2003/hermes-state` into `state/` using
   `STATE_REPO_TOKEN`, `persist-credentials: true`.
3. **Cache** pip/uv/Playwright/pnpm/npm and a separate cache for the Hermes
   install tree (`hermes-${os}-${HERMES_COMMIT}-v3`). The toolchain cache key
   uses `hashFiles('pm/lock.json')`, which is not present in the repository
   tree; it degrades to an empty key but still works. Worth fixing.
4. **Install Hermes** at pinned commit `98bed1c3bc8191beb32c3b0373f823d86ed593e3`
   via the official install script, unless the install cache hit has the same
   HEAD. Adds `~/.local/bin` to `PATH`, prints `hermes --version`.
5. **Apply patches** to a clean install: `git reset --hard` to the pinned
   commit, remove generated files (`slash_commands_keys.py`,
   `slash_commands_vault.py`, `slash_commands_tutorial.py`, `secrets_vault.py`,
   `hermes_cli/free_models.py`, `tools/secrets_tools.py`), then apply with
   `--recount`:
   * `patches/free-models.patch` — live-verified free catalog filtering, `/model`
     grouping, Cloudflare setup action, fail-closed selection, preserves Nous.
   * `patches/api-keys.patch` — encrypted vault, `/key`/`/vault`, agent tools,
     command registration, pending-value handling.
   * `patches/tutorial.patch` — `/tutorial` button-driven onboarding.
   * `patches/pending-pre-admission.patch` — consume pending vault/key replies
     before ordinary inbound admission.
   Then copies `verify_free_catalog.py`/`verify_api_keys.py` into the install,
   runs both smoke modules, and greps for key functions as a patch check.
6. **Prepare the Linux toolchain**: install Playwright, install Chromium with
   dependencies, launch/close a headless browser to prove it works.
7. **Restore Hermes state** from `state/` into `HERMES_HOME`
   (`${{ github.workspace }}/.hermes`): `config.yaml state.db sessions skills
   memory memories auth.json vault .env browser-profile`; remove Chromium
   `SingletonLock/Socket/Cookie/DevToolsActivePort` before starting.
8. **Load saved provider keys** via `scripts/export_provider_keys.py` (reads
   Actions secrets and the restored `.env`, masks/logs carefully).
9. **Enable the Telegram tool bundle** with `hermes tools enable --platform
   telegram secrets web browser terminal file code_execution vision image_gen
   tts skills todo memory session_search connections clarify delegation cronjob
   computer_use`, then verify each required toolset is enabled. This makes the
   gateway process trusted with the Telegram token and the state token.
10. **Configure the context-policy plugin** (`plugins/context-policy`), set
    `compression.threshold=0.70`, and set the agent system prompt from
    `prompts/agent_prompt.md` (secret-handling policy). Configure the persistent
    Chromium profile (`browser.user_data_dir=$HERMES_HOME/browser-profile`).
11. **Configure the free catalog**: copy `free-models.json` into the Hermes home,
    try `scripts/free_models.py` (on failure retain the checked-in catalog and
    hide untested models), run `scripts/configure_free_catalog.py`, then verify
    the catalog. Model selection fails closed if the catalog is stale (>36h).
12. **Pick a model**: `pin_model` if supplied, otherwise `scripts/free_model.py`
    selects a live-verified free model with credentials; set
    `model.provider`/`model.default`.
13. **Configure Telegram**: sanitize the token again, require `ALLOWED_CHAT_ID`
    (repository variable), run `scripts/configure_telegram.py`, `chmod 600
    .env`, verify `getMe`, the Telegram tool list and the vault directory.
14. **Run the gateway** via `python3 scripts/gateway_loop.py` with
    `STATE_REPO_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` in the environment.
15. **Save state** with `if: always()`: `bash scripts/save_hermes_state.sh`
    with `INCLUDE_BROWSER_PROFILE=1`.
16. **Chain next run** if `success()` and chaining was requested: `gh api
    repos/{repo}/dispatches -X POST -f event_type=hermes-agent
    -f client_payload[max_seconds]=19800 -f client_payload[chain]=true`.

The final save is after the gateway and uses `if: always()`, so it also runs
when the gateway fails or is stopped — unless the job is cancelled/timeout before
that step, or the push fails.

## 1.3 `scripts/gateway_loop.py` (the in-block supervisor)

* Env: `HERMES_HOME`, `STATE_DIR`, `WORKSPACE`, `GATEWAY_MAX_SECONDS` (default
  19800 = 5.5h), `GATEWAY_POLL_SECONDS` (30), `STATE_SAVE_SECONDS` (default
  300).
* Loop until the budget: if the budget is reached, SIGTERM the gateway, wait
  30s, then SIGKILL, and break.
* If the gateway is not running (or exited), restart it, up to **3 restarts
  total**; after that, log and exit 1.
* After a gateway has been alive for 20s, send a Telegram startup notice to
  `ALLOWED_CHAT_ID` (reads the token/chat from `.env` first, then the process
  environment).
* Every `STATE_SAVE_SECONDS`, run `scripts/save_hermes_state.sh` (check=False;
  a failed periodic save does not stop the loop).
* Log `alive=... uptime=...s` each poll; the gateway's stdout/stderr go to
  `state/logs/gateway.log`.
* On normal budget exit, return 0; on too many restarts, return 1.

So one block is a supervised gateway process with at most 3 crash restarts, a
5.5h wall budget, and state saves at least every 5 minutes.

## 1.4 `scripts/save_hermes_state.sh` (the durable store)

* Requires `STATE_DIR`, `HERMES_HOME`, `STATE_REPO_TOKEN`.
* Takes an exclusive `flock` on `$STATE_DIR/.save.lock` to serialize snapshots.
* Copies `config.yaml state.db sessions skills memory memories auth.json vault
  .env` and, when `INCLUDE_BROWSER_PROFILE=1`, `browser-profile` from
  `HERMES_HOME` to `STATE_DIR`.
* `cd`s into the state repo, sets a bot git identity, `git fetch origin main`,
  `git rebase origin/main` (fallback `git reset --hard origin/main`), stages all
  except `.save.lock`, commits only when there are changes, and pushes
  `HEAD` (to the checked-out branch).
* The state repo is the durable database: it contains chat/session history,
  logs, credentials/`.env`, the encrypted vault, and the browser profile. It
  must stay private. The public repo contains no secrets; the secrets are
  Actions secrets (`TELEGRAM_BOT_TOKEN`, `STATE_REPO_TOKEN`, optional provider
  keys) and the `ALLOWED_CHAT_ID` repository variable.

The save script hard-codes `origin/main`; if the state repo's default branch is
not `main`, the fallback reset can discard local snapshot work. A dedicated
`STATE_BRANCH` would be more robust (this relay adds that).

## 1.5 Chaining and the missing 24h bounds

The chain step runs only when the job succeeded and chaining was requested
(workflow input `chain=true`, or dispatch payload `chain=true`). It dispatches
another `hermes-agent` event with **fixed** `max_seconds=19800` and
`chain=true`. Consequences:

* There is **no end time and no max block count**. If the first manual run has
  `chain=true`, the relay keeps dispatching 5.5h blocks until a block fails,
  the dispatch fails, or someone stops it. It is an indefinite relay, not a
  24h window.
* Chained blocks do **not** carry `pin_model`, so a pinned model is not preserved;
  the next block re-selects from the catalog.
* The block length is fixed at 19800 for chains; the manual `max_seconds` input
  is not forwarded by the chain step.
* A failed block does not chain (the condition requires `success()`), but the
  final state save still runs via `if: always()`.
* The workflow is not scheduled; something must start the first block (manual
  dispatch or an external dispatcher). GitHub cron cannot emit
  `repository_dispatch`, and cron is separately unreliable/disable-able.

Other workflows: `hermes_preflight.yml` (manual checks/install/model selection),
`login-nous.yml` (manual OAuth device login into the private state), and
`browser_persist_test.yml` (manual browser persistence test). The active path
does not run `scripts/run_agent.py`; that legacy polling runner implements its
own Telegram queue and `jobs/*.json` scheduler and is not called by
`hermes.yml`.

## 1.6 What is worth extracting — and what is not

Worth extracting:

* A block shorter than the job cap, with a controlled shutdown and a final save.
* Periodic state snapshots so a lost VM does not lose the whole block.
* A private state repo as the durable store, with a scoped token.
* Chain-until-failure behavior as a build artifact, but with explicit bounds.
* The preference for the native gateway over the legacy polling runner.

Not sufficient for an unattended 24h run by itself:

* No window/end/max-blocks, so "24h" depends on human chaining or luck.
* No explicit failure policy beyond "stop chaining on failure".
* No single source of truth for the run identity/plan across blocks.
* No handling for a late/behind-schedule block (the chain simply starts the next
  5.5h block, drifting or catching up depending on timing).
* Cron is not a gateway scheduler, and the 6h job cap is close to the 5.5h block
  (only ~30m for everything else).

---

# Part 2 — This repository's relay

## 2.1 Design goals

1. **Unlimited by default**: `MAX_BLOCKS=0` keeps chaining until a failure
   (`ON_FAILURE=stop`), cancellation, or an explicit max. A finite window is
   optional (`dayloop-window.yml`/plan.py) and uses a bounded plan.
2. **Deterministic**: the same start/end/block/max produces the same blocks;
   each block knows its exact wall-clock slot.
3. **Durable**: state is restored before the block and saved periodically and at
   the end; a lost VM loses at most one checkpoint interval.
4. **Observable**: a block result JSON, a heartbeat, a job summary, logs, and a
   state repo history make the run auditable.
5. **Reusable**: any agent command, any state items, optional prefix; Hermes is
   an adapter, not a hard dependency.

## 2.2 The plan (`scripts/plan.py`)

Input: `start_epoch`, `end_epoch` (or duration/end_at), `block_seconds`,
`max_blocks`, `index`.

Rules:

* Validate: end > start, 60 ≤ block_seconds ≤ 19800 (5.5h, leaving 30m under
  the 360m job cap), max_blocks ≥ 1.
* Walk the window: a block normally lasts `block_seconds`; the last block ends
  at `end_epoch`.
* If a tiny tail remains (≤ MIN_TAIL_SECONDS=600) and there is room, absorb it
  into the previous block; if the remaining window fits in one more block and at
  least one block remains, extend the current block to the end rather than
  creating a tiny block.
* If `max_blocks` is exhausted before `end_epoch`, the plan is invalid
  (`ok=false`, exit 3) with the uncovered seconds. It never silently drops time.
* Output: the full plan plus the selected block (`index`, start, end, seconds,
  `last`), `covered_seconds`, `missing_seconds`, `is_last`.

Optional-window default 24h/5.5h/5 → blocks of 19800, 19800, 19800, 19800,
7200 seconds. A 24h/5.5h/4 plan exits 3 with 7200 uncovered. A 300s window
with a 5.5h block is one 300s block.

## 2.3 The supervisor (`scripts/dayloop_supervisor.py`)

One invocation = one block. Inputs via environment: block start/end, index,
run identity, agent command/mode, restarts, checkpoint interval, shutdown
margin, lag grace, failure policy, state paths.

Behavior:

* **Wait for the slot** if the job starts before `block_start`; if now is past
  `block_end + BLOCK_LAG_GRACE_SECONDS` (default 900s), stop with
  `behind_schedule` and do **not** chain (no catch-up burst); if only slightly
  past, `missed` and chain if not last.
* **Run the agent** with `bash -lc` in the workspace, with a clean block
  environment (`BLOCK_INDEX`, `BLOCK_START_EPOCH`, `BLOCK_END_EPOCH`,
  `BLOCK_SECONDS`, `RUN_ID`, `RUN_DIR`, `TASK_FILE`, `STATE_DIR`,
  `WORKSPACE`, `AGENT_MODE`). The agent inherits the rest of the job environment
  (see trust notes).
* **Resident mode**: keep the agent running until `block_end - shutdown margin`.
  If it exits on its own before the boundary, restart it (up to
  `AGENT_RESTARTS`, default 2) with exponential backoff (capped 30s). An exit 0
  at the very boundary is treated as a clean budget end.
* **Task mode**: run the agent once; exit 0 means `agent_completed` and the block
  ends early; a non-zero exit restarts up to the limit, then fails.
* **Checkpoints**: every `CHECKPOINT_SECONDS` (default 300; 0 disables periodic
  but not the final save), run `state_sync.sh save`. Two consecutive failures
  produce `checkpoint_failed` and stop the block (exit 4) rather than continue
  on stale state.
* **Shutdown**: at the deadline, stop the agent (SIGTERM to the process group on
  POSIX; `taskkill /T` on Windows), wait 30s (5s on Windows), then kill; record
  `forced_kill`.
* **Final save**: always attempt `state_sync.sh save`, including after failures.
  If the final save fails and the block otherwise succeeded, the block becomes
  `final_save_failed` (exit 4) and does not chain, to avoid continuing on stale
  state.
* **Result**: write `run/block-<i>.json` (schema 1) with status, ok,
  should_chain, agent exit, restarts, checkpoints, checkpoint failures, final
  save result, forced kill, agent seconds, error, timing; write
  `run/heartbeat.json`; append to `run/supervisor.log`.
* Exit codes: `0` budget/agent_completed/missed (should_chain false only for
  last/behind), `3` agent_failed, `4` checkpoint_failed/final_save_failed,
  `5` internal_error/invalid. With `on_failure=continue`, a non-last failure
  gets `should_chain=true` and exit 0/3 accordingly? (The supervisor returns 3
  for agent_failed even with continue; the workflow's gate treats `continue` as
  success and chains. The block result is the source for the summary/chain.)

The supervisor deliberately uses **wall-clock seconds** for the block budget and
monotonic time for durations/intervals; mixing them (a real bug found in
testing) would compare an epoch against uptime and never budget.

## 2.4 State sync (`scripts/state_sync.sh`)

* `STATE_DIR` is a git checkout of the state repo. `STATE_ITEMS` is a
  newline/space-separated list of extra workspace paths; `run` is always included.
* `STATE_PREFIX` prepends a path component for the extra items only (not `run`):
  for Hermes, `STATE_PREFIX=.hermes` and `STATE_ITEMS=config.yaml state.db
  sessions ...` maps `$WORKSPACE/.hermes/<item>` ↔
  `snapshot/.hermes/<item>`.
* Save: fetch/rebase (or reset) onto `origin/<branch>`, copy each item into
  `snapshot/` (removing stale items), stage all except `.save.lock`, commit only
  if there are changes, push `HEAD:<branch>` with an `Authorization: basic`
  header built from the token (so the token is not left in `.git/config` when
  `persist-credentials: false`). If rebase fails, reset to the remote and copy
  after the reset; the workspace copy is the source of truth.
* Restore: align to the remote, then copy `snapshot/` items into the workspace,
  replacing the workspace item. Missing snapshot items are left alone (e.g. a
  first run with no `.hermes` yet).
* Lock: `flock` when available, a `mkdir` fallback otherwise.
* The state repo must have an initial commit/branch; a missing branch fails the
  checkout/restore with a clear error.

## 2.5 The bounded window workflow (`.github/workflows/dayloop-window.yml`)

Triggers: `workflow_dispatch` and `repository_dispatch` (`dayloop-window`). The
perpetual loop (`loop.yml`, 2.5a) is the simpler default; this workflow is for
fixed windows/plans.

1. **Checkout relay**.
2. **Resolve plan/run identity**: normalize booleans/mode/failure policy; require
   `STATE_REPO` and (non-demo) `AGENT_COMMAND`; default the demo agent; compute
   run start/end (from `run_start_epoch`/`end_at`/duration); run `plan.py` for
   the requested index; export block start/end/is_last/run id/end ISO; write a
   plan table and the full plan JSON to the job summary. A plan failure stops
   the job before touching state.
3. **Checkout the state repo** (separate repo or same repo/branch) with
   `persist-credentials: false`.
4. **Restore state**.
5. **Run the block** with the supervisor (`continue-on-error: true` so the
   summary/chain/gate can run regardless).
6. **Read the result** (`run/block-<i>.json`), write outputs and a result table;
   if the file is missing, mark it missing and do not chain.
7. **Chain the next block** if `should_chain` and `chain=true`: POST
   `repository_dispatch` with `event_type=dayloop`, the next index, the same run
   start/end, block/max settings, agent command/mode, failure policy, demo flag,
   state repo/branch/prefix/items, and the task file. The dispatch is a new
   run of the same workflow, so it re-checks out the code, restores state, and
   runs its slot.
8. **Final gate**: if plan resolution failed → fail. If the block succeeded and
   chaining failed → fail. If the block failed and `on_failure=stop` → fail and
   no chain. If `on_failure=continue` → success (with a warning) after the chain
   attempt. If the chain step itself failed → fail.

Concurrency: one group per `state_repo/state_branch`, `cancel-in-progress:
false`; a second run queues rather than writing the same state concurrently.
The job timeout is 360m; the block cap is 19800s.

The demo workflow (`dayloop-demo.yml`) creates a `state-demo` branch if needed,
dispatches the first block with `demo=true`, the stub agent, 15s checkpoints, 0
restarts, and the requested block count/duration/failure index. The chain runs
are ordinary `dayloop-window.yml` runs.

### 2.5a The perpetual loop (`.github/workflows/loop.yml`)

Triggers: `workflow_dispatch` and `repository_dispatch` (`loop`).

1. Resolve one block: `LOOP_COMMAND` (or the demo stub), `STATE_REPO`,
   `STATE_BRANCH`, `STATE_PATH`, `BLOCK_SECONDS` (input/override or repo
   variable, 60..19800), `MAX_BLOCKS` (0 = unlimited), `ON_FAILURE`,
   `CHECKPOINT_SECONDS`, `AGENT_RESTARTS`, `AGENT_MODE`. Compute `IS_LAST` from
   `MAX_BLOCKS`/`BLOCK_INDEX`, a block window now→now+duration, and a run id.
   No plan is needed: each run is one fixed-duration block.
2. Checkout/restore/save exactly as 2.5, with `STATE_ITEMS=STATE_PATH` (plus
   the always-synced `run/` logs).
3. Run the block with the supervisor; `IS_LAST` decides whether the result
   should chain. Demo mode uses `bash examples/demo_agent.sh` and this repo's
   `state-demo` branch (no secrets).
4. Read `run/block-<i>.json`, write the summary, and chain with
   `repository_dispatch` (`event_type=loop`) carrying only `block_index`,
   `block_seconds`, `max_blocks`, `chain`, `demo`, and `fail_block` (6 payload
   properties). The next run re-resolves the static config from the repo
   variables/demo mode, so the payload stays small.
5. Final gate: same matrix (block failure + `ON_FAILURE=stop` → red;
   `continue` → yellow/success; chain failure → red; last block → no chain).

This is the primary unlimited "runs all day by restarting itself" workflow
(`MAX_BLOCKS=0` by default): manual or dispatcher-started, no cron/hidden
scheduler. The bounded 2.5 workflow adds the deterministic window plan; the
perpetual loop does not need a fixed end.

## 2.6 State machine and failure matrix

Block states: `waiting` → `running` → (`budget` | `agent_completed` | `missed` |
`agent_failed` | `checkpoint_failed` | `final_save_failed` | `behind_schedule` |
`internal_error`). Success states can chain (unless last/behind); failures chain
only with `on_failure=continue`; `behind_schedule` never chains.

| Failure | Detection | Default result | Chain? |
| --- | --- | --- | --- |
| Agent exits non-zero | supervisor exit code | restart up to N, then `agent_failed` (3) | no (stop) / yes (continue) |
| Agent hangs | block deadline | graceful stop, `budget` | yes (if not last) |
| Checkpoint save fails | two consecutive failures | `checkpoint_failed` (4) | no (stop) / yes (continue) |
| Final save fails | final save return code | `final_save_failed` (4) | no |
| Job starts late/behind | now > block_end + grace | `behind_schedule` | no |
| Block slightly missed | now > block_end within grace | `missed` | yes (if not last) |
| Invalid plan/max blocks | plan.py exit 3 | job fails before state | no |
| State branch/token missing | checkout/restore | job fails before the block | no |
| Chain dispatch fails | `gh api` | chain step failure → final gate fails | attempt made, run red |
| Agent crashes repeatedly | restart limit | `agent_failed` | as policy |

## 2.7 Timing math and the job cap

* Job cap: 360m (21600s). Block cap: 19800s (330m) → 1800s (30m) for setup,
  final save, summary, and dispatch. Keep setup (checkout, install, Playwright,
  catalog refresh) well under 30m; use caches.
* Optional window: 24h / 5.5h = 4.36 → 5 blocks (4×5.5h + 2h). With
  max_blocks=4 the plan is invalid (2h uncovered); the relay refuses rather than
  silently ending 2h early. The perpetual loop does not use this plan; it is
  unlimited by default.
* A block may start late (queued/cached slow) but still ends at its wall-clock
  slot end; the agent runs for less time. A block that is far behind stops
  instead of firing several missed blocks back-to-back.
* The next block is dispatched after the current block's final save, so the
  inter-block gap is checkout/restore/setup/dispatch (seconds to a few minutes,
  depending on the job), not zero. This is not a real-time service.

## 2.8 Trust boundaries and security

* The **public code repo** may expose Actions logs. Do not print secrets or
  sensitive agent output there; use a private repo for sensitive workloads.
* The **state repo** is the durable store: sessions, memory, logs, `.env`,
  possibly the vault and browser profile. Keep it private; scope a fine-grained
  PAT to that repo only (Contents: read/write). The demo's `state-demo` branch
  in a public repo contains only demo logs.
* The agent process inherits the job environment, including
  `STATE_REPO_TOKEN`/`GITHUB_TOKEN`, by design (the original gateway also runs
  trusted with its tokens). Treat the agent command/plugins as trusted code;
  don't feed untrusted content that can exfiltrate credentials.
* The state sync uses a token header rather than persisting credentials in
  `.git/config`; the workflow still checks out with `persist-credentials: false`.
* Secrets are never written into the repo files. `SETUP.md`/docs contain
  placeholders, not tokens.

## 2.9 What this relay deliberately does not do

* It does not install/configure Hermes or a model catalog; those are adapter
  responsibilities (see USAGE for the Hermes repo).
* It does not provide a Telegram bot, web UI, or persistent process; the agent
  command does.
* It does not use cron for the relay; it is manual/dispatched. Cron is only a
  possible best-effort starter with caveats.
* It does not guarantee parallel blocks or multiple writers: concurrency is
  serialized per state repo/branch.

## 2.10 Test coverage and the integration demo

Unit/integration tests (12) cover: 24h plan shape, contiguity, insufficient
max blocks, tail absorption, short windows, invalid windows, quiet CLI output;
state save/restore with and without a prefix; supervisor budget + checkpoint +
cross-block restore (block 2 sees block 1's log); agent failure stop; and task
mode early completion. The GitHub Actions demo (3 blocks × 60s by default, plus
`fail_block`) exercises the real relay: dispatch, checkout, restore, run, save,
chain, final block, and the state branch. A real unlimited check with
`MAX_BLOCKS=0` ran blocks 0-2 and dispatched block 3 (then canceled to stop),
confirming no 24h/day cap. The `tests.yml` workflow runs the unit
tests/syntax checks on push/PR.
