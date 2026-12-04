#!/usr/bin/env bash
# safe_push.sh - YGG common push contract (plan section 7.2). WS-1 original; copies must be byte-identical.
#
# Caller (workflow) order:
#   git add -- $COMMIT_PATHS
#   git diff --cached --quiet || git commit -m "$COMMIT_MSG"
#   scripts/safe_push.sh
# Env:
#   COMMIT_PATHS   space-separated paths this run owns (required)
#   COMMIT_MSG     message for the post-conflict re-commit (default "chore: safe_push regenerate")
#   DRY_RUN        "true" -> skip
#   GITHUB_REF_NAME  must be "main" to push (anything else -> skip)
#   SAFE_PUSH_REF  target branch (default main)
#   REGENERATE_CMD optional render override; must equal an allowlisted command
#   SAFE_PUSH_DROPS_FILE  consecutive-drop counter file (restored/saved by actions/cache)
#   SAFE_PUSH_SLEEP_SCALE multiplier for the 7s/14s back-off (tests use 0)
# Config (repo root): scripts/regenerate_allowlist.txt ("render:<glob>:<cmd>", "collect:<glob>:<cmd>"),
#   scripts/ledgers.txt (glob per line; "dir/" = append-only per-run files), scripts/precious.txt (glob per line).
set -euo pipefail

REF="${SAFE_PUSH_REF:-main}"
SCALE="${SAFE_PUSH_SLEEP_SCALE:-1}"
DROPS_FILE="${SAFE_PUSH_DROPS_FILE:-${RUNNER_TEMP:-/tmp}/ygg-drops/count}"
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"

log() { printf 'safe_push: %s\n' "$*"; }
summary() { printf '%s\n' "$*" >> "$SUMMARY" 2>/dev/null || true; }

if [ "${DRY_RUN:-false}" = "true" ] || [ "${GITHUB_REF_NAME:-}" != "main" ]; then
  log "skip (DRY_RUN=${DRY_RUN:-false}, ref=${GITHUB_REF_NAME:-unset})"
  summary "safe_push: skip"
  exit 0
fi

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
CFG="$ROOT/scripts"
ALLOW="$CFG/regenerate_allowlist.txt"
LEDGERS="$CFG/ledgers.txt"
PRECIOUS="$CFG/precious.txt"
read -r -a PATHS <<< "${COMMIT_PATHS:-}"
if [ "${#PATHS[@]}" -eq 0 ]; then
  log "COMMIT_PATHS is empty"; exit 1
fi

# --- allowlist ---------------------------------------------------------------
allow_lines() {
  if [ -f "$ALLOW" ]; then grep -vE '^\s*(#|$)' "$ALLOW" || true; fi
}
is_allowed_cmd() {
  local want="$1" line cmd
  while IFS= read -r line; do
    cmd="${line#*:}"; cmd="${cmd#*:}"
    [ "$cmd" = "$want" ] && return 0
  done < <(allow_lines)
  return 1
}
if [ -n "${REGENERATE_CMD:-}" ] && ! is_allowed_cmd "$REGENERATE_CMD"; then
  log "REGENERATE_CMD is not in scripts/regenerate_allowlist.txt"
  echo "::error title=safe_push::REGENERATE_CMD not allowlisted"
  exit 1
fi

match_globfile() { # file path -> 0 if path matches any glob line in file
  local list="$1" path="$2" g
  [ -f "$list" ] || return 1
  while IFS= read -r g; do
    case "$g" in ''|'#'*) continue ;; esac
    if [[ "$g" == */ ]]; then [[ "$path" == "$g"* ]] && return 0; continue; fi
    # shellcheck disable=SC2053
    [[ "$path" == $g ]] && return 0
  done < "$list"
  return 1
}
regen_cmd_for() { # kind path -> prints command
  local kind="$1" path="$2" line rest glob cmd
  while IFS= read -r line; do
    [[ "$line" == "$kind:"* ]] || continue
    rest="${line#*:}"; glob="${rest%%:*}"; cmd="${rest#*:}"
    # shellcheck disable=SC2053
    if [[ "$path" == $glob ]]; then
      if [ "$kind" = "render" ] && [ -n "${REGENERATE_CMD:-}" ]; then cmd="$REGENERATE_CMD"; fi
      printf '%s' "$cmd"; return 0
    fi
  done < <(allow_lines)
  return 1
}

# --- drop counter --------------------------------------------------------------
prev_drops=0
if [ -f "$DROPS_FILE" ]; then prev_drops="$(tr -dc '0-9' < "$DROPS_FILE")"; prev_drops="${prev_drops:-0}"; fi
write_drops() { mkdir -p "$(dirname "$DROPS_FILE")"; printf '%s\n' "$1" > "$DROPS_FILE"; }

# --- worktree hygiene (stash everything outside the commit) --------------------
STASHED=0
# shellcheck disable=SC2317  # invoked via trap
cleanup() {
  if [ "$STASHED" = "1" ]; then git stash drop -q >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
if [ -n "$(git status --porcelain)" ]; then
  summary "safe_push: stashed uncommitted/untracked files:"
  git status --porcelain | sed 's/^/    /' >> "$SUMMARY" 2>/dev/null || true
  git stash push -u -q -m "safe_push $$"
  STASHED=1
fi

git fetch -q origin "$REF"
if [ -z "$(git rev-list "origin/$REF..HEAD")" ]; then
  log "nothing to push"
  write_drops 0
  exit 0
fi

DROPPED=0
resolve_conflict() {
  local local_head="$1" base f tmp cmd ran=" " conflicted added changed
  base="$(git merge-base "$local_head" "origin/$REF")"
  conflicted="$(git diff --name-only --diff-filter=U || true)"
  git rebase --abort
  added="$(git diff --name-only --diff-filter=A "$base" "$local_head" -- "${PATHS[@]}")"
  changed="$(git diff --name-only --diff-filter=M "$base" "$local_head" -- "${PATHS[@]}")"
  tmp="$(mktemp -d)"
  for f in $added; do mkdir -p "$tmp/$(dirname "$f")"; git show "$local_head:$f" > "$tmp/$f"; done
  git reset -q --hard "origin/$REF"

  for f in $added; do
    if git cat-file -e "origin/$REF:$f" 2>/dev/null; then
      echo "::warning title=safe_push_upstream_kept::$f exists upstream; upstream version kept"
      summary "safe_push: upstream kept for $f"
    else
      mkdir -p "$(dirname "$f")"; cp "$tmp/$f" "$f"
    fi
  done

  for f in $changed; do
    case " $conflicted " in *" $f "*) continue ;; esac
    # non-conflicting modification: re-apply our hunk on top of upstream
    if ! git diff --binary "$base" "$local_head" -- "$f" | git apply --3way -q 2>/dev/null; then
      conflicted="$conflicted $f"
    fi
  done

  for f in $conflicted; do
    case " $added " in *" $f "*) continue ;; esac
    if match_globfile "$PRECIOUS" "$f"; then
      echo "::error title=safe_push_precious::precious file conflict: $f"
      exit 1
    elif cmd="$(regen_cmd_for render "$f")"; then
      if [[ "$ran" != *" $cmd "* ]]; then
        log "render: $cmd"; bash -c "$cmd"; ran="$ran$cmd "
        echo "::warning title=safe_push_regenerated::$f regenerated after conflict"
      fi
    elif cmd="$(regen_cmd_for collect "$f")"; then
      if [[ "$ran" != *" $cmd "* ]]; then log "collect: $cmd"; bash -c "$cmd"; ran="$ran$cmd "; fi
    elif match_globfile "$LEDGERS" "$f"; then
      git show "$local_head:$f" > "$tmp/ours.ledger"
      if ! python3 "$CFG/merge_ledger.py" "$tmp/ours.ledger" "$f" "$f"; then
        echo "::error title=safe_push_ledger::ledger merge failed: $f"; exit 1
      fi
    else
      DROPPED=$((DROPPED + 1))
      echo "::warning title=safe_push_dropped::$f modification dropped (conflict, not regenerable)"
      summary "safe_push_dropped: $f"
    fi
  done
  rm -rf "$tmp"

  git add -A -- "${PATHS[@]}"
  git diff --cached --quiet || git commit -q -m "${COMMIT_MSG:-chore: safe_push regenerate}"
}

attempt=1
while [ "$attempt" -le 3 ]; do
  git fetch -q origin "$REF"
  pre_rebase="$(git rev-parse HEAD)"
  if git rebase -q "origin/$REF" >/dev/null 2>&1; then
    :
  else
    if [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]; then
      resolve_conflict "$pre_rebase"
    else
      log "rebase failed without conflict state"; exit 1
    fi
  fi
  if [ -z "$(git rev-list "origin/$REF..HEAD")" ]; then
    log "nothing left to push"
    break
  fi
  if git push -q origin "HEAD:$REF"; then
    log "pushed (attempt $attempt)"
    break
  fi
  if [ "$attempt" -eq 3 ]; then
    echo "::error title=safe_push::push failed 3 times"; exit 1
  fi
  sleep $(( (attempt == 1 ? 7 : 14) * SCALE ))
  attempt=$((attempt + 1))
done

if [ "$DROPPED" -gt 0 ]; then
  total=$((prev_drops + 1))
  write_drops "$total"
  summary "safe_push_dropped count=$DROPPED consecutive_runs=$total"
  if [ "$total" -ge 2 ]; then
    echo "::error title=safe_push_dropped::modifications dropped in 2 consecutive runs"
    exit 1
  fi
else
  write_drops 0
fi
exit 0
