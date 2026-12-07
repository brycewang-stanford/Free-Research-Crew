#!/usr/bin/env bash
# Count the skills bundled in this hub.
#
# A "skill" = a directory shipping a SKILL.md file. We count every SKILL.md
# under skills/ (case-insensitive). Note: aggregator collections re-bundle
# other collections inside themselves, so this is a raw file count and includes
# those vendored copies — it is the headline number shown on the README.
#
# Usage: ./scripts/count-skills.sh
set -euo pipefail
cd "$(dirname "$0")/.."

# One walk of the tree, grouped by collection (a second walk per collection
# used to double the run time). Collections are submodule directories, not
# symlinks, so this sees the same files the per-directory walk did.
list=$(find skills -iname 'SKILL.md')
total=$(printf '%s\n' "$list" | awk 'NF { n++ } END { print n + 0 }')
echo "skills (SKILL.md under skills/): ${total}"

echo
echo "per-collection breakdown:"
{
  for d in skills/*/; do [ -d "$d" ] && printf 'DIR/%s\n' "$(basename "$d")"; done
  printf '%s\n' "$list"
} | awk -F/ '
  $1 == "DIR" { order[++n] = $2; next }
  NF > 2 { count[$2]++ }
  END { for (i = 1; i <= n; i++) printf "  %5s  %s\n", count[order[i]] + 0, order[i] }
' | sort -rn
