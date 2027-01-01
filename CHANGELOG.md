# Changelog

## Unreleased

- Make the default model explicit: unlimited (`MAX_BLOCKS=0`) with the bounded
  24h window optional; update the README/ARCHITECTURE framing, `/init`
  examples/print, and the generated SETUP.md.
- Update the repository description and docs cross-links.

## 1.0.0 — bounded 24h relay

* Add a deterministic block plan (`scripts/plan.py`) with a 5.5h block cap,
  tail absorption, uncovered-window detection, and selected-block output.
* Add a per-block supervisor (`scripts/dayloop_supervisor.py`): resident/task
  modes, restarts with backoff, periodic and final state saves, graceful
  shutdown, heartbeat, block-result JSON, behind-schedule/missed handling, and
  exit codes for the workflow.
* Add git-backed state sync (`scripts/state_sync.sh`) with an optional prefix
  (for a Hermes home), locking, rebase/reset alignment, commit-only-on-change,
  and token-header pushes.
* Add the relay workflow (`.github/workflows/dayloop.yml`) with plan resolution,
  state checkout/restore, block execution, result/summary, chain dispatch, and a
  final gate; one concurrency group per state repo/branch.
* Add a no-secret demo workflow (`dayloop-demo.yml`) that creates a
  `state-demo` branch and runs chained blocks with a stub agent, plus a
  `fail_block` mode to test stop-on-failure.
* Add a tests workflow and 12 unit/integration tests covering plan math, state
  save/restore with/without a prefix, supervisor budget/checkpoints/cross-block
  restore, failure stop, and task-mode early completion.
* Add `scripts/init.py` as the `/init` entry point (copy/adapt, write SETUP.md,
  optionally create the private state repo, optionally push).
* Add English documentation: extracted analysis of `ysrg2003/hermes` (including
  its unbounded chain, fixed 19800/360 timing, cron facts, and gaps), the new
  architecture/failure matrix/trust notes, adoption guides (standalone, existing
  Hermes repo, non-Hermes commands), and troubleshooting.
* Explicitly document the original system's behavior: no gateway cron, manual/
  chained start, private state repo, 5-minute saves, final browser-profile
  save, and the lack of a 24h end/max-block bound.
