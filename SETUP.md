# Setup

This repository was initialized with `scripts/init.py`.

| Setting | Value |
| --- | --- |
| Target repository | `ysrg2003/dayloop-loop` |
| Visibility | private |
| State repository | `ysrg2003/dayloop-loop-state` |
| Default loop command (`LOOP_COMMAND`) | `bash examples/heartbeat.sh` |

## First run checklist

1. Create the state repo (private) and give it at least one commit:
   `gh repo create ysrg2003/dayloop-loop-state --private --add-readme`
2. In the target repository, set the repository variable `STATE_REPO` to the state repo
   and, if the state repo is a different repository, add the secret `STATE_REPO_TOKEN`
   (fine-grained PAT: Contents read/write on the state repo only).
3. Set the repository variable `LOOP_COMMAND` to the command/workflow for one
   block (any command/workflow, not just AI), or pass it at dispatch. For the
   optional bounded window, also set `AGENT_COMMAND`.
4. Run the demo first: Actions → Dayloop demo → Run workflow. It uses a dedicated
   `state-demo` branch and needs no secrets.
5. Then start the perpetual chain with Dayloop loop → Run workflow: a short block
   (for example 600s), a small MAX_BLOCKS, verify the chain, and only then use
   5.5h defaults. `MAX_BLOCKS=0` is unlimited by default (keeps chaining until
   failure/cancel/explicit max); for a fixed 24h window, use Dayloop window instead.

The relay requires a Linux runner (ubuntu-latest), a state branch that exists,
and one relay per state repo/branch.  See docs/USAGE.md for the full guide,
including adoption inside an existing Hermes repository.
