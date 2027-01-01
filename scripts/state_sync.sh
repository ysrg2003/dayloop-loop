#!/usr/bin/env bash
# Snapshot/restore the durable state into a git-backed state repo.
#
#   state_sync.sh restore   copy snapshot/<prefix>/<item> from the state repo into $WORKSPACE
#   state_sync.sh save      copy $WORKSPACE/<prefix>/<item> into snapshot/<prefix>/<item>, commit, push
#
# The state repo must already be checked out at $STATE_DIR (one branch, normally
# the default branch).  "run" is always durable and lives at the workspace root;
# STATE_ITEMS are optional extra items (for Hermes: config.yaml, state.db,
# sessions, ...).  STATE_PREFIX prepends a path component to those items, which
# is how you map a Hermes home such as $WORKSPACE/.hermes without changing the
# relay layout.
set -euo pipefail

ACTION="${1:-}"
WORKSPACE="${WORKSPACE:-$PWD}"
STATE_DIR="${STATE_DIR:?STATE_DIR is required}"
STATE_BRANCH="${STATE_BRANCH:-main}"
STATE_ITEMS_RAW="${STATE_ITEMS:-.hermes}"
STATE_PREFIX="${STATE_PREFIX:-}"
STATE_TOKEN="${STATE_REPO_TOKEN:-}"
GIT_IDENTITY_NAME="${GIT_IDENTITY_NAME:-hermes-dayloop}"
GIT_IDENTITY_EMAIL="${GIT_IDENTITY_EMAIL:-hermes-dayloop@users.noreply.github.com}"

log() { printf '[state_sync] %s\n' "$*" >&2; }
die() { log "ERROR: $*"; exit 1; }

[ -n "$ACTION" ] || die "usage: $0 restore|save"
case "$ACTION" in restore|save) ;; *) die "action must be restore or save" ;; esac
[ -d "$STATE_DIR/.git" ] || die "STATE_DIR is not a git checkout: $STATE_DIR"
if [ -n "$STATE_PREFIX" ]; then
  case "$STATE_PREFIX" in
    /*|*..*|"") die "STATE_PREFIX must be a relative path component (got: $STATE_PREFIX)" ;;
  esac
fi

# "run" is always durable: it holds the heartbeat, block results and agent logs.
ITEMS=("run")
while IFS= read -r item; do
  [ -n "$item" ] && ITEMS+=("$item")
done < <(printf '%s\n' "$STATE_ITEMS_RAW")

for item in "${ITEMS[@]}"; do
  item="${item#./}"
  case "$item" in
    ""|.|..|*..*) die "invalid state item: $item" ;;
  esac
done

GIT_B64=""
if [ -n "$STATE_TOKEN" ]; then
  GIT_B64="$(printf '%s' "x-access-token:${STATE_TOKEN}" | base64 | tr -d '\n')"
fi

git_state() {
  if [ -n "$GIT_B64" ]; then
    git -c "http.extraHeader=AUTHORIZATION: basic ${GIT_B64}" -C "$STATE_DIR" "$@"
  else
    git -C "$STATE_DIR" "$@"
  fi
}

align_remote() {
  git_state fetch origin "$STATE_BRANCH" || die "git fetch origin $STATE_BRANCH failed"
  if git_state rebase "origin/$STATE_BRANCH" >/dev/null 2>&1; then
    log "rebased onto origin/$STATE_BRANCH"
  else
    # The last save before a crash may be local-only.  Re-read the remote and
    # re-copy from the workspace after this point, so nothing already copied is
    # lost by the reset.
    log "rebase failed; resetting to origin/$STATE_BRANCH"
    git_state reset --hard "origin/$STATE_BRANCH" || die "git reset failed"
  fi
}

path_for() {
  # $1 = prefix (may be empty), $2 = item
  if [ -n "$1" ]; then printf '%s/%s' "$1" "$2"; else printf '%s' "$2"; fi
}

copy_items() {
  local mode="$1" item prefix src dst
  for item in "${ITEMS[@]}"; do
    if [ "$item" = "run" ]; then prefix=""; else prefix="$STATE_PREFIX"; fi
    src="$WORKSPACE/$(path_for "$prefix" "$item")"
    dst="$STATE_DIR/snapshot/$(path_for "$prefix" "$item")"
    if [ "$mode" = "restore" ]; then
      if [ -e "$dst" ]; then
        mkdir -p "$(dirname "$src")"
        rm -rf "$src"
        cp -a "$dst" "$src"
        log "restored $(path_for "$prefix" "$item")"
      else
        log "snapshot has no $(path_for "$prefix" "$item"); leaving workspace path alone"
      fi
    else
      if [ -e "$src" ]; then
        mkdir -p "$(dirname "$dst")"
        rm -rf "$dst"
        cp -a "$src" "$dst"
        log "saved $(path_for "$prefix" "$item")"
      else
        rm -rf "$dst"
        log "workspace has no $(path_for "$prefix" "$item"); removed it from the snapshot"
      fi
    fi
  done
}

commit_push() {
  cd "$STATE_DIR"
  git config user.name "$GIT_IDENTITY_NAME"
  git config user.email "$GIT_IDENTITY_EMAIL"
  git add -A -- . ':(exclude).save.lock'
  if git diff --cached --quiet; then
    log "no state changes"
    return 0
  fi
  git commit -m "chore: state snapshot $(date -u +%Y%m%dT%H%M%SZ)" >/dev/null
  git_state push origin "HEAD:$STATE_BRANCH" || die "git push origin $STATE_BRANCH failed"
  log "pushed state snapshot"
}

if command -v flock >/dev/null 2>&1; then
  exec 9>"$STATE_DIR/.save.lock"
  flock 9
else
  # Portable fallback for environments without util-linux (e.g. plain bash on
  # Windows); the real runner has flock and uses the atomic lock above.
  LOCK_DIR="$STATE_DIR/.save.lock.dir"
  until mkdir "$LOCK_DIR" 2>/dev/null; do sleep 1; done
  trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT
fi

align_remote
copy_items "$ACTION"

if [ "$ACTION" = "save" ]; then
  # An empty state repo has no HEAD yet; allow the first commit.
  if ! git_state rev-parse --verify HEAD >/dev/null 2>&1; then
    git_state commit --allow-empty -m "chore: initialize state" >/dev/null
  fi
  commit_push
fi
