#!/usr/bin/env bash
# Free-Research-Crew — one-shot setup.
# Fetches every bundled submodule (skills/, systems/, benchmarks/, lists/) shallowly.
set -euo pipefail

cd "$(dirname "$0")"

# Clone this many submodules at once (git 2.9+); ARS_JOBS=1 clones one at a time.
jobs="${ARS_JOBS:-8}"

echo "==> Initializing top-level submodules (shallow)..."
git submodule update --init --depth 1 --jobs "$jobs"

if [ "${ARS_SKIP_NESTED_SUBMODULES:-0}" != "1" ]; then
  echo "==> Initializing declared nested submodules (best effort)..."
  ARS_JOBS_INNER="$jobs" git submodule foreach --quiet '
    if [ -f .gitmodules ]; then
      echo "  nested: ${sm_path}"
      git submodule update --init --recursive --depth 1 --jobs "$ARS_JOBS_INNER" || {
        echo "  warning: nested submodule update failed in ${sm_path}; continuing" >&2
      }
    fi
  '
else
  echo "==> Skipping nested submodules because ARS_SKIP_NESTED_SUBMODULES=1."
fi

count=$(git submodule status | wc -l | tr -d ' ')
echo "==> Done. $count submodules ready."
echo "    skills/     -> reusable agent skills & plugin collections"
echo "    systems/    -> end-to-end research systems & agents"
echo "    benchmarks/ -> autonomous-research / ML-engineering benchmarks"
echo "    lists/      -> curated awesome-lists & surveys"
echo "    note: many collections define same-named skills; install collections into"
echo "          agent profiles deliberately. See catalog/collisions.json or"
echo "          serve the repo root and open site/collisions.html."
echo
if [ -f scripts/check-repo.py ]; then
  python3 scripts/check-repo.py || true
  echo
fi

echo "Tip: update top-level submodules later with:  git submodule update --remote --merge"
