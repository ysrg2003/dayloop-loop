# Daily task (example)

This file is exposed to the agent as `TASK_FILE`.  The built-in demo agent does
not read it (it is a stub used to prove the plumbing).  A real agent command
should read this file and do bounded, idempotent work.

Example shape:

1. Inspect the current state in `run/` and the restored state directory.
2. Do one bounded unit of work (for example: summarize new issues/commits,
   poll a queue, or refresh a report).
3. Append the result and a short status line to `run/` (the state sync includes
   `run`, so the next block can see it).
4. Exit 0 on success, non-zero on a retryable/terminal failure.  The supervisor
   restarts the agent `AGENT_RESTARTS` times before marking the block failed.

Keep the work idempotent: the block may be restarted, resumed, or re-run after
a runner loss.  Do not assume the block receives a fresh environment; state
comes from the state repo snapshot, and the workspace is otherwise disposable.
