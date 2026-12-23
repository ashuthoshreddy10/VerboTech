#!/usr/bin/env bash
# Run the backend suite in four parallel groups, each with its own database.
# Usage: ./run_tests.sh [python]
set -u
cd "$(dirname "$0")/confidence-backend"
py=${1:-python}
logs=$(mktemp -d)
base=$(cygpath -m "$logs" 2>/dev/null || echo "$logs")
mods=($(ls tests/test_*.py | sed 's#/#.#; s#\.py$##'))
# Some tests import librosa directly. Groups sharing numba's cache can crash each
# other on Linux while it fills (see _load_pitch_tracker in ml/audio/prosody.py).
numba=${TMPDIR:-/tmp}/verbotech-numba-tests
numba=$(cygpath -m "$numba" 2>/dev/null || echo "$numba")
pids=()
for g in 0 1 2 3; do
  group=()
  for i in "${!mods[@]}"; do [ $((i % 4)) = "$g" ] && group+=("${mods[$i]}"); done
  NUMBA_CACHE_DIR="$numba/$g" DATABASE_URL="sqlite:///$base/$g.db" "$py" -X faulthandler -m unittest "${group[@]}" >"$logs/$g.log" 2>&1 &
  pids+=($!)
done
status=0
for g in 0 1 2 3; do
  wait "${pids[$g]}"
  code=$?
  if [ "$code" != 0 ]; then
    status=1
    cat "$logs/$g.log"
    # Over 128 means killed by a signal: 137 out of memory, 139 a native crash.
    echo "Group $g exited with code $code"
    # On GitHub, put the failures on the pull request itself.
    if [ -n "${GITHUB_ACTIONS:-}" ]; then
      detail=$(sed -nE '/^(FAIL|ERROR): /,$p' "$logs/$g.log")
      [ -n "$detail" ] || detail=$(sed -n "/^Fatal Python error/,\$p" "$logs/$g.log" | grep -v "^Extension modules")
      [ -n "$detail" ] || detail=$(tail -n 60 "$logs/$g.log" | tail -c 3500)
      detail="Exit code $code"$'\n'"${detail:0:3500}"
      detail=${detail//'%'/%25}
      detail=${detail//$'\r'/}
      echo "::error title=Backend tests, group $g::${detail//$'\n'/%0A}"
    fi
  fi
  grep -E '^(Ran|OK|FAILED)' "$logs/$g.log"
done
exit $status
