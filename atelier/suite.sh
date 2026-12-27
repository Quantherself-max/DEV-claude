#!/bin/bash
# Suite complète, un module par processus, 4 à la fois : bash atelier/suite.sh [python] [dossier de sortie] [modules…]
# Bon si la dernière ligne dit « 0 en échec ». À passer deux fois avant de publier : Python récent, puis Python 3.9 (celui de certains PC).
PY="${1:-python3}"; OUT="${2:-$(mktemp -d)}"; shift 2 2>/dev/null || shift $#
mkdir -p "$OUT"; cd "$(dirname "$0")/../terminal" || exit 1
L="$*"; [ -z "$L" ] && L=$(ls tests/test_*.py | xargs -n1 basename | sed 's/\.py$//')
export PY OUT
echo $L | tr ' ' '\n' | xargs -P 4 -I{} sh -c 'timeout 400 "$PY" -B -m unittest -q tests.{} > "$OUT/{}.txt" 2>&1; echo "code $?" >> "$OUT/{}.txt"'
n=0; bad=0; for m in $L; do n=$((n+1)); [ "$(tail -n 1 "$OUT/$m.txt")" = "code 0" ] || { bad=$((bad+1)); echo "ÉCHEC $m : $OUT/$m.txt"; }; done
echo "$n modules, $(for m in $L; do grep -h '^Ran' "$OUT/$m.txt"; done | awk '{s+=$2} END {print s+0}') tests, $bad en échec"
[ $bad = 0 ]
