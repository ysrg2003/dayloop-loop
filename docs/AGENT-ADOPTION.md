# Adoption guide for an AI agent — Dayloop unlimited system

This doc tells an AI agent (or a human) how to use the ready Dayloop system in a
project. The canonical copy-paste prompt is in
[`prompts/adoption-prompt.md`](../prompts/adoption-prompt.md); read that first,
then use the details below.

## What the system is

Dayloop is a GitHub Actions runner that executes one command/workflow per block,
saves state in a git state repo, and dispatches the next block with
`repository_dispatch`. Default block: 5.5h (19800s, max allowed). With
`MAX_BLOCKS=0` (default) the chain is **unlimited**: it keeps going until a block
fails with `ON_FAILURE=stop`, you cancel it, or you set a max. The optional
bounded window (`dayloop-window.yml` + `scripts/plan.py`) is for a fixed 24h/window
with a final short block.

It is **not AI-specific**. It can run any shell command, long-running service, or
GitHub workflow (`gh workflow run <workflow>` / a dispatch). Hermes/AI is only one
use case. For a one-shot command/workflow set `AGENT_MODE=task` so the block ends
when it exits and the loop continues; for a long-running service keep
`AGENT_MODE=resident` (default). In resident mode a one-shot command is restarted
within the block up to `AGENT_RESTARTS`.

## Choose the mode

| Need | Workflow | Key settings |
| --- | --- | --- |
| Unlimited, one long-running command/service | `loop.yml` / "Dayloop loop" | `LOOP_COMMAND`, `BLOCK_SECONDS=19800`, `MAX_BLOCKS=0`, `AGENT_MODE=resident` |
| Unlimited, one-shot command/workflow per block | `loop.yml` | `LOOP_COMMAND` (e.g. `gh workflow run ...`), `AGENT_MODE=task`, `MAX_BLOCKS=0` |
| Fixed 24h/bounded window with a plan | `dayloop-window.yml` / "Dayloop window" | `AGENT_COMMAND`, `BLOCK_SECONDS`, `DURATION_SECONDS`, `MAX_BLOCKS`, `END_AT` |
| Quick smoke test (no secrets) | `dayloop-demo.yml` / "Dayloop demo" | 3x60s, non-AI heartbeat, `state-demo` branch |
| Unlimited example (non-AI heartbeat) | `example-unlimited.yml` / "Dayloop unlimited example" | default 5.5h/block, `MAX_BLOCKS=0`; quick check 60s/3 |

## Copy-paste prompt

Use [`prompts/adoption-prompt.md`](../prompts/adoption-prompt.md) verbatim as the
AI agent's context/user message. It tells the agent to inspect the project,
choose the mode, preflight, install with `init.py --command`, configure variables/
secret, test with the demo/short unlimited run, verify real GitHub runs/state, and
stop only for a genuine credential/2FA/permission blocker. Do not let it claim
success without checking the runs and block results.

## Detailed steps

### 1. Preflight

* Target repo with Actions enabled; Linux runner (`ubuntu-latest`).
* `gh auth status` valid; permission to create/set variables/secrets and dispatch.
* A command/workflow that is actually runnable (executable bit/`bash`, or a
  workflow that exists). The system does not install/configure your agent/runtime.
* State store: a private git repo (recommended) or a dedicated branch with at
  least one commit. Separate state repo + fine-grained PAT with Contents: read/
  write on that repo only (+ Metadata: read) if `GITHUB_TOKEN` is not enough.
  Same repo/branch is acceptable for a test.
* Secrets are never committed. Use `gh secret set STATE_REPO_TOKEN` (it prompts
  without echoing) or your secret manager.

### 2. Install

Preferred (in the target repo):

```bash
python3 scripts/init.py --out .   --state-repo <owner>/<state>   --command "<command-or-workflow>"   --push
```

`--command` accepts any command/workflow (not just AI); `--agent-command` is a
deprecated alias. For a new repo, add `--owner/--name`, `--public`,
`--create-state-repo` as needed. Or copy the workflow/scripts/tests/examples/docs
into the project. `--out .` is in-place. The init writes `SETUP.md` and can create
the private state repo.

### 3. Configure repository variables

For `loop.yml` (unlimited/perpetual):

* `LOOP_COMMAND` — the command/workflow for one block (any command/workflow).
* `STATE_REPO`, `STATE_BRANCH` (default `main`), `STATE_PATH` (default `state`).
* `BLOCK_SECONDS` (default `19800`; allowed 60..19800), `MAX_BLOCKS`
  (`0` = unlimited/default, or N to stop), `ON_FAILURE` (`stop` default or
  `continue`).
* `AGENT_MODE` (`resident` default for long-running services; `task` for one-shot
  commands/workflows), `CHECKPOINT_SECONDS` (300), `AGENT_RESTARTS` (2),
  `TASK_FILE` (optional).
* `STATE_REPO_TOKEN` secret only if the state repo is separate and needed.

For `dayloop-window.yml` (bounded), the command input is `AGENT_COMMAND`; the
window inputs are `BLOCK_SECONDS`, `DURATION_SECONDS`/`END_AT`, `MAX_BLOCKS`,
`ON_FAILURE`, `CHAIN`, `STATE_REPO`, `STATE_BRANCH`, `DEMO`, etc. The window uses
`plan.py` to validate the window/blocks.

### 4. Test first

1. **No-secrets smoke:** "Dayloop demo" (3x60s, non-AI heartbeat, `state-demo`
   branch). Expect three successful loop runs, `final_save_ok=true`,
   `should_chain=true` until the last, and `carried=block=N` in the next log.
2. **Short unlimited/example:** "Dayloop unlimited example" with
   `block_seconds=60`, `max_blocks=3` (or 3 blocks), verify the same. For an
   unlimited check use `max_blocks=0` with 60s blocks, observe 2-3 blocks and the
   next dispatch, then cancel the chain; do not leave a long test running.
3. **Stop-on-failure:** rerun with `fail_block=1` (1-based; 0 = never). The first
   block should fail, the chain should stop, and the run should be red (default
   `ON_FAILURE=stop`). This proves the failure path, not just the happy path.
4. Check the state branch `snapshot/run/block-*.json`, the logs, and the chain
   dispatch. A missing result or a failed final save is a real failure; do not
   ignore it.

### 5. Real run / stop

* Real unlimited: "Dayloop loop" -> Run (`demo=false`, `block_index=0`,
  `chain=true`), or dispatch `event_type=loop`. The first block runs, saves, and
  dispatches the next. Unlimited by default.
* Stop: cancel the newest run in the chain (the current block gets its
  grace/final save), or set `MAX_BLOCKS` and start a fresh chain, or
  `ON_FAILURE=stop` on a block failure. There is no hidden scheduler; the chain
  is the scheduler. The first block must be dispatched/started at least once.
* Bounded 24h: "Dayloop window" with `block_seconds=19800`, `max_blocks=5`,
  `duration_seconds=86400` (last block 2h), or `end_at`.

### 6. Verify with real data

Check the run conclusions, the block result JSON (`status`, `ok`,
`final_save_ok`, `should_chain`, `checkpoints`, `restarts`, `agent_exit`), the
state branch snapshot, the logs (`carried=block=N`), and the next dispatch. A
green check mark without the block result/state is not enough. If a block fails:
read the log/result and fix the command/workflow, token, state branch, or
permissions; do not blindly retry. A failed final save is treated as a block
failure (exit 4) rather than continuing on stale state.

## Constraints / honest caveats

* Block length 60..19800s; job timeout 360m; 19800 leaves 30m for setup/final
  save/chain. Keep setup well under that margin.
* GitHub Actions minutes/quotas apply; each block is a job on a new VM. The
  system is not real-time: there is dispatch/setup overhead between blocks, and a
  resident process is responsive only while its runner is alive.
* The chain is manual/dispatcher-started; cron is not used for the chain (cron
  can be delayed and scheduled workflows can be disabled after 60 days). If you
  add a cron starter, treat it as best-effort.
* State sync is git-based; large items (browser profile, big logs) make
  checkpoints slow and the state repo large. Keep periodic items small.
* The agent/command is trusted code and inherits the job environment (including
  `STATE_REPO_TOKEN`); do not feed it untrusted content that can exfiltrate
  credentials, and scope the token tightly. The state repo must be private if it
  contains sessions/secrets/browser data. The demo `state-demo` branch is not for
  real data.
* GitHub Actions can be delayed/queued; the system is a pattern, not a hosted
  guarantee. For guaranteed always-on/low-latency work, an always-on VM/systemd
  or a managed runtime may be more appropriate; keep this repo as the deploy
  source.

## FAQ

* **Is this only for AI agents?** No. Any command/workflow; the default example
  is a non-AI heartbeat.
* **Does it stop after 24h?** No. `MAX_BLOCKS=0` is unlimited. The 24h window is
  optional (`dayloop-window.yml`).
* **Can it run a one-shot workflow?** Yes: set `AGENT_MODE=task` and use
  `gh workflow run <workflow>`/a dispatch as the command; the block ends when it
  exits and the loop continues. In resident mode it is restarted within the block
  up to `AGENT_RESTARTS` (or wrap it in a loop).
* **Do I need a separate state repo?** Recommended for real state; a same-repo
  branch is fine for tests. Use a private repo and a scoped token.
* **Why not cron?** The chain is dispatcher/manual; cron is at best a
  best-effort starter. The first block must be started.
* **What if the AI agent has no token/2FA?** It should stop and ask for exactly
  the missing credential/permission, not hand back a plan. Routine setup can be
  done autonomously.

## Arabic summary (for the human)

* النظام مش خاص بـ AI: أي command/workflow يشتغل عليه، والـ chain افتراضيًا
  unlimited (`MAX_BLOCKS=0`) مع save state بين البلوكات.
- الـ example الافتراضي heartbeat غير AI؛ للـ real استخدم `Dayloop loop` مع
  `LOOP_COMMAND` (أو `AGENT_COMMAND` للـ window) و`AGENT_MODE` حسب لو الأمر
  resident ولا one-shot.
- ابدأ بالديمو/تجربة قصيرة بلا secrets، اختبر الفشل/الإيقاف، وبعدين الـ real؛
  كل state في repo خاص (أو branch للاختبار) وتوكن scoped.
- الإيقاف: cancel أحدث run، أو `MAX_BLOCKS`، أو فشل بلوك مع `ON_FAILURE=stop`.
- الـ 24h اختياري (`dayloop-window.yml`)، مش شرط.
- البرومبت الجاهز: `prompts/adoption-prompt.md`؛ التفاصيل: هذا الملف و
  `README.md` / `docs/USAGE.md`.

## Links

* [README](../README.md) — overview/quick start
* [USAGE](USAGE.md) — adoption/installation/config/troubleshooting
* [ARCHITECTURE](ARCHITECTURE.md) — design/extracted original
* [prompts/adoption-prompt.md](../prompts/adoption-prompt.md) — copy-paste prompt
