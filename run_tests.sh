#!/usr/bin/env bash
# Run the backend suite in four parallel groups, each with its own database.
# Usage: ./run_tests.sh [python]
set -u
cd "$(dirname "$0")/confidence-backend"
py=${1:-python}
logs=$(mktemp -d)
base=$(cygpath -m "$logs" 2>/dev/null || echo "$logs")
mods=($(ls tests/test_*.py | sed 's#/#.#; s#\.py$##'))
pids=()
for g in 0 1 2 3; do
  group=()
  for i in "${!mods[@]}"; do [ $((i % 4)) = "$g" ] && group+=("${mods[$i]}"); done
  DATABASE_URL="sqlite:///$base/$g.db" "$py" -m unittest "${group[@]}" >"$logs/$g.log" 2>&1 &
  pids+=($!)
done
status=0
for g in 0 1 2 3; do
  if ! wait "${pids[$g]}"; then status=1; cat "$logs/$g.log"; fi
  grep -E '^(Ran|OK|FAILED)' "$logs/$g.log"
done
exit $status
