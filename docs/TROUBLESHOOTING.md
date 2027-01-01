# Troubleshooting

Start with the run summary and the block result:

```bash
gh run list --workflow=dayloop-window.yml --limit 10
gh run view <run-id>          # steps + summary
gh run watch <run-id>
gh run view <run-id> --log | grep -E 'dayloop|state_sync|Error|error' | tail -80
```

The block result is in the workspace during the run and in the state repo at
`run/block-<index>.json` after the final save. `run/heartbeat.json` and
`run/supervisor.log` show liveness/checkpoints. The job summary has the plan and
the result table.

## Plan / start

| Symptom | Cause | Fix |
| --- | --- | --- |
| `plan.py` exit 3, "N seconds would be uncovered" | `max_blocks` is too small for `duration_seconds`/`end_at` at `block_seconds` | Increase `max_blocks`, reduce `block_seconds`, or shorten the window. The relay refuses to drop time. |
| `block_seconds` must be <= 19800 | The block would be too close to/over the 6h job cap | Use ≤ 19800 (5.5h); keep setup margin. |
| `STATE_REPO is empty` | No `state_repo` input and no `STATE_REPO` variable | Set the repository variable or pass `state_repo`. |
| `AGENT_COMMAND is empty` (non-demo) | No command/input/variable | Set `agent_command` or `vars.AGENT_COMMAND`; use `demo=true` for the stub. |
| `Remote branch not found` on the state checkout | The state branch/initial commit does not exist | Create the state repo/branch with a commit (`gh repo create ... --add-readme`), or correct `state_branch`. |
| `Agent command exited 127` / `not found` | The command/script is missing, not executable, or a Windows path was used on Linux | Use an absolute/relative Linux path, `chmod +x`, and a command that exists on the runner (`bash -lc` semantics). |
| Agent exits immediately repeatedly | Agent error/config, or resident mode with a one-shot command | Check the agent output/log; use `agent_mode=task` for one-shot work; raise/lower `agent_restarts` deliberately. |

## State / sync

| Symptom | Cause | Fix |
| --- | --- | --- |
| `git fetch origin ... failed` / auth failed | Token missing/invalid, no push permission, or wrong state repo/branch | Check `STATE_REPO_TOKEN` scope (Contents read/write on the state repo) and `state_branch`. For the same repo, the fallback `GITHUB_TOKEN` works. |
| `rebase failed; resetting...` | Divergence between the local state checkout and the remote (usually another writer/cancel) | The script resets to the remote and copies from the workspace; ensure one relay per state repo/branch (concurrency group). Re-run/check the block result. |
| Checkpoints fail twice → `checkpoint_failed` | Disk, git auth, lock, or large item/size issue | Check the state_sync log in the block log; free space, fix auth, reduce/large items, or increase `checkpoint_seconds` cautiously. |
| Final save fails → `final_save_failed` (4) | Same as above, or the state repo is full/unavailable | Fix and restart a window; the block deliberately does not chain on stale state. |
| Changes not in the state repo | Restore/save used a different prefix/branch/workspace, or the item did not exist | Check `state_prefix`/`state_items` and the state repo branch; `run` is always synced. For Hermes, `state_prefix=.hermes` and the flat items under `$WORKSPACE/.hermes`. |
| `.hermes` missing in the snapshot | First run/no prior state, or the agent uses a different home | Verify `HERMES_HOME`/workspace path; set `state_prefix`/`state_items` to match. |
| Browser profile changes lost | `browser-profile` not in `state_items` | Add it only if needed (large; every checkpoint will include it). The original included it only in the final save; this relay syncs the configured items at every checkpoint. |
| State lock/mkdir fallback hangs | Another save is running and the fallback `mkdir` lock is held | Wait; a crashed holder may need manual cleanup of `.save.lock.dir` in the state repo checkout (not the committed snapshot). Use the runner's `flock` where available. |

## Blocks / chaining

| Symptom | Cause | Fix |
| --- | --- | --- |
| No next run after a successful block | `chain=false`, last block, `should_chain=false`, or the chain step failed/dispatch was rejected | Check the block result `should_chain`, the job summary, and the chain step log. Verify the workflow/file is on the default branch (dispatch triggers the workflow file) and `contents: write`/`actions: write` permissions. |
| Run stops after a block with `agent_failed` | `on_failure=stop` (default) and the agent failed after restarts | Fix the agent, then start a new window (or dispatch the next block manually with the same run start/end/index from the summary/logs). Use `on_failure=continue` only if you want the relay to keep going despite failures. |
| Block status `missed` | The job started after the block end but within the lag grace (900s) | Usually harmless: it chains the next block. If frequent, the previous block/setup is too slow or the queue is delayed. |
| Block status `behind_schedule` | The block ended more than the grace ago; the relay refuses a catch-up burst | Start a new window or manually run the intended block; check for long blockages/cancels. The window is bounded, not a catch-up engine. |
| Chained block uses a different model/settings | The relay carries the generic agent command/settings, not Hermes-specific `pin_model`; your adapter may re-select | Extend the chain payload/adapter to carry your pin/model, or configure the model deterministically in the agent/prepare step. |
| Chain dispatches but the next run is queued | Concurrency group per state repo/branch is busy (another run/manual dispatch) | Wait for the active run; a queued manual run will start later. Avoid manual runs while the relay is active. |
| Demo block 2 has no `carried=` line | State restore/save did not include `run`, or the state branch was not used, or the previous block failed early | Check `state_items`/`run` sync, the state branch, and the previous block result. The demo uses `state-demo` and `run` (always included). |

## Hermes-specific

| Symptom | Cause | Fix |
| --- | --- | --- |
| Gateway starts but no Telegram response | Telegram not configured, token/allowed chat missing, or another runtime owns the bot | Configure the bot/allowed chat in the prepare/state; run one runtime per bot token; check `getMe` and the allowed users. |
| Hermes installed but the command fails | Missing model/catalog/provider config, patches, or toolsets | The relay does not install/configure Hermes; use the original prepare steps in your `agent_command`/prepare script, or pin a model/config. |
| State restored but sessions empty | Wrong prefix/items (old flat state vs new `.hermes` prefix), or a new state repo | Migrate/copy the old state under `.hermes/` or start fresh; verify the snapshot paths. |
| `/model` catalog empty/stale | The relay does not refresh the catalog; the original `free_models.yml` does | Run the catalog refresh workflow / configure the catalog in your prepare step; the original fails closed if the catalog is stale. |
| Two gateways/bots conflict | Original and relay (or two relay runs) share a token/state | Use one runtime per bot token/state; separate tokens/state if you need parallel deployments. |

## Tests / local

| Symptom | Cause | Fix |
| --- | --- | --- |
| Tests fail on Windows with path errors | The supervisor/test assumes POSIX paths; the workflow targets Linux | Run the tests on Linux/ubuntu (or WSL); the real target is GitHub's Linux runner. The supervisor has a Windows path helper for `/c/...`, but shell tools (`flock`, `sort -V`) assume a Unix-like environment. |
| `flock: command not found` | Minimal environment | The state sync falls back to a `mkdir` lock; the GitHub runner has `flock`. |
| `python3` missing | Minimal runner | Use `ubuntu-latest` with the provided Python, or `actions/setup-python`. |

## Recovering a specific block

1. Note the run start/end, block index, and status from the summary/logs.
2. Inspect `run/block-<index>.json`, `heartbeat.json`, and `supervisor.log` in the
   state repo (or the run logs).
3. Fix the cause. If you need to re-run that block, dispatch `dayloop-window.yml`
   manually with the same `run_start_epoch`/`end_at` (or duration), `block_index`
   set to the block, and the same agent/state settings. The plan is deterministic,
   so the slot times match; the supervisor will run that slot (or mark it
   missed/behind if the time has passed). For a missed past block, start a new
   window or run a deliberate short window for the remaining work.
4. Make the agent idempotent; a re-run may redo work since the last checkpoint.
