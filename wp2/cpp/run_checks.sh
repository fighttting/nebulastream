#!/usr/bin/env bash
# Build wp2cpp, run the unit tests, then replay S, S_disordered, M and L with scan and grid and
# compare against data/<D>/reference_*.csv byte for byte (cmp) and with wp2/tools/compare_results.py.
#
# Extra cell sizes: GRID_CELLS="0.001 0.01 0.1" ./run_checks.sh (default: 0.01).
# Data directory: WP2_DATA (default: <repo>/data). Outputs: <repo>/out/cpp/<D>-<index>/.
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
data="${WP2_DATA:-$repo/data}"
outroot="$repo/out/cpp"
cells="${GRID_CELLS:-0.01}"

make -C "$here" -s all || { echo "BUILD FAILED"; exit 1; }
"$here/build/tests" || { echo "UNIT TESTS FAILED"; exit 1; }

fail=0
printf '\n%-14s %-10s %-10s %-10s %-10s\n' dataset index cmp_match cmp_count compare.py
for d in S S_disordered M L; do
    configs=("scan:")
    for c in $cells; do configs+=("grid:$c"); done
    for cfg in "${configs[@]}"; do
        index="${cfg%%:*}"
        cell="${cfg#*:}"
        label="$index${cell:+-$cell}"
        out="$outroot/$d-$label"
        args=(--stream "$data/$d/vbb_updates.jsonl" --rects "$data/rectangles.csv" --out "$out" --index "$index")
        [ -n "$cell" ] && args+=(--cell-size "$cell")
        if ! "$here/build/wp2cpp" "${args[@]}" > /dev/null; then
            printf '%-14s %-10s RUN FAILED\n' "$d" "$label"
            fail=1
            continue
        fi
        cm=OK; cc=OK; py=OK
        cmp -s "$out/matches.csv" "$data/$d/reference_matches.csv" || { cm=DIFF; fail=1; }
        cmp -s "$out/counts.csv" "$data/$d/reference_counts.csv" || { cc=DIFF; fail=1; }
        PYTHONDONTWRITEBYTECODE=1 python3 "$repo/wp2/tools/compare_results.py" "$out/matches.csv" "$data/$d/reference_matches.csv" > /dev/null &&
            PYTHONDONTWRITEBYTECODE=1 python3 "$repo/wp2/tools/compare_results.py" "$out/counts.csv" "$data/$d/reference_counts.csv" > /dev/null ||
            { py=FAIL; fail=1; }
        printf '%-14s %-10s %-10s %-10s %-10s\n' "$d" "$label" "$cm" "$cc" "$py"
    done
done

if [ "$fail" -eq 0 ]; then echo "ALL CHECKS PASSED"; else echo "SOME CHECKS FAILED"; fi
exit "$fail"
