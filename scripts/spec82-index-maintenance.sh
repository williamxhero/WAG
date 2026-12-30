#!/usr/bin/env bash
set -euo pipefail

# Task Center shell_file entry point. Inputs and database are owned by the job account.
gateway=()
if [[ ${1:-} == --gateway ]]; then
    gateway=(--gateway)
    shift
fi
poll=()
if [[ ${#gateway[@]} -gt 0 && $# -eq 6 && $1 == --poll-approved && $2 == /* && $3 == /* && $5 == /* && $6 == /* ]]; then
    poll=("$2" "$3" "$4" "$5")
    database=$6
elif [[ $# -eq 2 && $1 == /* && $2 == /* ]]; then
    input=(--manifest "$1")
    database=$2
elif [[ $# -eq 3 && $1 == --inbox && $2 == /* && $3 == /* ]]; then
    input=(--inbox "$2")
    database=$3
elif [[ $# -eq 4 && $1 == --publish-batch && $2 == /* && $3 == /* && $4 == /* ]]; then
    input=(--publish-batch "$2" --inbox "$3")
    database=$4
else
    printf 'Usage: %s ABSOLUTE_MANIFEST ABSOLUTE_DATABASE\n' "$0" >&2
    printf '       %s [--gateway] --inbox ABSOLUTE_INBOX ABSOLUTE_DATABASE\n' "$0" >&2
    printf '       %s [--gateway] --publish-batch ABSOLUTE_BATCH ABSOLUTE_INBOX ABSOLUTE_DATABASE\n' "$0" >&2
    printf '       %s --gateway --poll-approved CATALOG POLICY ORIGIN INBOX DATABASE\n' "$0" >&2
    exit 2
fi

if [[ ${#gateway[@]} -gt 0 && $(realpath -m -- "$database") != "$database" ]]; then
    printf 'Expected canonical gateway index path.\n' >&2
    exit 2
fi
database=$(realpath -m -- "$database")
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

if [[ ${#poll[@]} -gt 0 ]]; then
    exec python3 -B "$script_dir/spec82-subscription-poll.py" "${poll[@]}" "$database"
fi
exec python3 -B "$script_dir/spec82-index-ingest.py" "${gateway[@]}" "${input[@]}" --database "$database"
