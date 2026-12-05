#!/usr/bin/env bash
set -euo pipefail

TESTS_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PACKAGE_DIR="$(cd -- "$TESTS_DIR/.." && pwd -P)"
ROOT="$(cd -- "$PACKAGE_DIR/../.." && pwd -P)"
STATE_PARENT="$TESTS_DIR/.state"
# All modes share the fixture's build directory and must hold the same lock.
LOCK="$STATE_PARENT/postgres-test.lock"
PROJECT_SUFFIX="$(printf '%s' "$TESTS_DIR" | sha256sum | cut -c1-12)"
SERVER_ONLY=""
VERBOSE=0
COMPILER_INPUT="${TERRANE:-$ROOT/target/release/terrane}"

while (($#)); do
  case "$1" in
    --terrane)
      (($# >= 2)) || { echo "--terrane requires a compiler path" >&2; exit 2; }
      COMPILER_INPUT="$2"
      shift 2
      ;;
    --postgres-only|--mysql-only|--oracle-mysql-only)
      if [[ -n "$SERVER_ONLY" && "$SERVER_ONLY" != "$1" ]]; then
        echo "--postgres-only, --mysql-only, and --oracle-mysql-only are mutually exclusive" >&2
        exit 2
      fi
      SERVER_ONLY="$1"
      shift
      ;;
    -v|--verbose)
      VERBOSE=1
      shift
      ;;
    *)
      echo "unknown option: $1" >&2
      exit 2
      ;;
  esac
done
COMPILER="$(realpath -- "$COMPILER_INPUT")"
PY_ARGS=(--terrane "$COMPILER")
if (( VERBOSE )); then
  PY_ARGS+=(-v)
fi

# Refuse symlinked state paths before creating the lock or touching data.
[[ ! -L "$STATE_PARENT" && (! -e "$STATE_PARENT" || -d "$STATE_PARENT") ]] || {
  echo "refusing unsafe dbkit state parent: $STATE_PARENT" >&2
  exit 2
}
mkdir -p -- "$STATE_PARENT"
[[ ! -L "$STATE_PARENT" && "$(realpath -- "$STATE_PARENT")" == "$TESTS_DIR/.state" ]] || {
  echo "refusing non-canonical dbkit state parent: $STATE_PARENT" >&2
  exit 2
}
[[ ! -L "$LOCK" && (! -e "$LOCK" || -f "$LOCK") ]] || {
  echo "refusing unsafe dbkit test lock: $LOCK" >&2
  exit 2
}
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "dbkit tests already running (lock: $LOCK)" >&2
  exit 2
fi

CHILD_PID=""
PORT_OUTPUT=""
ACTIVE_STACKS=()
STARTING_CHILD=0
PENDING_SIGNAL=""
PENDING_CODE=0
run_owned() {
  STARTING_CHILD=1
  python3 "$TESTS_DIR/run_owned.py" "$@" 9>&- &
  CHILD_PID=$!
  STARTING_CHILD=0
  if [[ -n "$PENDING_SIGNAL" ]]; then
    on_signal "$PENDING_SIGNAL" "$PENDING_CODE"
  fi
  local status=0
  wait "$CHILD_PID" || status=$?
  CHILD_PID=""
  return "$status"
}
reset_state() {
  local backend="$1" image="$2" state_dir="$STATE_PARENT/$1"
  local expected="$TESTS_DIR/.state/$backend"
  [[ "$state_dir" == "$expected" && ! -L "$STATE_PARENT" && ! -L "$state_dir" ]] || {
    echo "refusing unsafe $backend data reset: $state_dir" >&2
    return 2
  }
  mkdir -p -- "$state_dir"
  [[ ! -L "$state_dir" && "$(realpath -- "$state_dir")" == "$expected" ]] || {
    echo "refusing non-canonical $backend data reset: $state_dir" >&2
    return 2
  }
  run_owned docker run --rm --user 0:0 --entrypoint sh \
    -v "$state_dir:/data" "$image" \
    -ec 'find /data -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +'
}
stack_project() {
  printf 'dbkit-%s-%s' "${1/#postgres/pg}" "$PROJECT_SUFFIX"
}
start_stack() {
  local backend="$1" image="$2" container_port="$3" dsn_variable="$4"
  local dsn_scheme="${5:-$backend}"
  local state_dir="$STATE_PARENT/$backend"
  [[ ! -L "$state_dir" && (! -e "$state_dir" || -d "$state_dir") ]] || {
    echo "refusing unsafe $backend data directory: $state_dir" >&2
    return 2
  }
  local compose=(docker compose -p "$(stack_project "$backend")" -f "$TESTS_DIR/compose.$backend.yaml")
  local port
  ACTIVE_STACKS=("$backend" "${ACTIVE_STACKS[@]}")
  # A failed stop must prevent any destructive reset.
  run_owned "${compose[@]}" down --remove-orphans
  reset_state "$backend" "$image"
  run_owned "${compose[@]}" up -d --wait
  PORT_OUTPUT="$(mktemp)"
  if ! run_owned "${compose[@]}" port "$backend" "$container_port" >"$PORT_OUTPUT"; then
    return 1
  fi
  port="$(awk -F: '{print $NF}' "$PORT_OUTPUT")"
  rm -f -- "$PORT_OUTPUT"
  PORT_OUTPUT=""
  if [[ ! "$port" =~ ^[0-9]+$ ]]; then
    echo "could not determine $backend host port" >&2
    return 1
  fi
  export "$dsn_variable=$dsn_scheme://dbkit_test:dbkit_test@127.0.0.1:$port/dbkit_test"
}
cleanup() {
  local status=$?
  trap - EXIT
  trap '' INT TERM
  if [[ -n "$PORT_OUTPUT" ]]; then
    rm -f -- "$PORT_OUTPUT"
  fi
  local backend project
  for backend in "${ACTIVE_STACKS[@]}"; do
    project="$(stack_project "$backend")"
    if ! python3 "$TESTS_DIR/run_owned.py" --cleanup docker compose -p "$project" \
      -f "$TESTS_DIR/compose.$backend.yaml" down --remove-orphans 9>&-; then
      echo "failed to stop $backend Compose project $project" >&2
      (( status != 0 )) || status=1
    fi
  done
  exit "$status"
}
on_signal() {
  local signal="$1" code="$2"
  if (( STARTING_CHILD )); then
    PENDING_CODE="$code"
    PENDING_SIGNAL="$signal"
    return
  fi
  trap '' INT TERM
  echo "received $signal; stopping dbkit test run" >&2
  if [[ -n "$CHILD_PID" ]]; then
    kill -TERM -- "$CHILD_PID" 2>/dev/null || :
    wait "$CHILD_PID" 2>/dev/null || :
    CHILD_PID=""
  fi
  exit "$code"
}
trap cleanup EXIT
trap 'on_signal INT 130' INT
trap 'on_signal TERM 143' TERM

if [[ -z "$SERVER_ONLY" || "$SERVER_ONLY" == --postgres-only ]]; then
  start_stack postgres postgres:19-bookworm 5432 DBKIT_POSTGRES_DSN
fi
case "$SERVER_ONLY" in
  ""|--mysql-only)
    start_stack mysql mariadb:13 3306 DBKIT_MYSQL_DSN
    ;;
  --oracle-mysql-only)
    start_stack oracle-mysql mysql:9 3306 DBKIT_MYSQL_DSN mysql
    ;;
esac
export TERRANE="$COMPILER"
if [[ -z "$SERVER_ONLY" ]]; then
  run_owned "$COMPILER" test "$PACKAGE_DIR"
  run_owned python3 "$TESTS_DIR/test_database.py" "${PY_ARGS[@]}"
fi
if [[ -z "$SERVER_ONLY" || "$SERVER_ONLY" == --postgres-only ]]; then
  run_owned python3 "$TESTS_DIR/test_postgres.py" "${PY_ARGS[@]}"
fi
case "$SERVER_ONLY" in
  ""|--mysql-only|--oracle-mysql-only)
    run_owned python3 "$TESTS_DIR/test_mysql.py" "${PY_ARGS[@]}"
    ;;
esac
