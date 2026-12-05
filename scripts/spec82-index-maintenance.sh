#!/usr/bin/env bash
set -euo pipefail

# Task Center shell_file entry point. Inputs and database are owned by the job account.
if [[ $# -ne 2 || $1 != /* || $2 != /* ]]; then
    printf 'Usage: %s ABSOLUTE_MANIFEST ABSOLUTE_DATABASE\n' "$0" >&2
    exit 2
fi

manifest=$1
database=$(realpath -m -- "$2")
script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
umask 077

# Keep the descriptor alive through exec, including while the Python process evaluates the batch.
exec 9>>"$database.schedule.lock"
flock -n -E 75 9 || {
    status=$?
    if [[ $status -eq 75 ]]; then
        printf 'Index maintenance already running.\n' >&2
    fi
    exit "$status"
}

exec python3 -B "$script_dir/spec82-index-ingest.py" --manifest "$manifest" --database "$database"
