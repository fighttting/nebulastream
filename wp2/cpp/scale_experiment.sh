#!/usr/bin/env bash
# Scale experiment: when does the grid beat the scan?
#
# 1. Scaled streams from data/L (scale_data.py, seed 42): SIZES x {dense, spread} -> out/scale/
# 2. 54 rectangles per stream (gen_rectangles.py): area fractions 0.01%..50% x 9 centres (3x3 over the
#    stream's active bounding box).
# 3. Correctness: Python latest_by.py (scan, up to PY_MAX vehicles) vs C++ scan vs C++ grid 0.01 / 0.05,
#    all byte-identical (cmp).
# 4. C++ --bench (median of RUNS) for scan and grid 0.005 / 0.01 / 0.05 / 0.1.
# 5. Region-size sweep on REGION_STREAM: rectangle side = 0.01 / 0.05 / 0.1 / 0.5 of the extent,
#    49 rectangles each (7x7 centres).
# All results go to out/scale/results.csv (one line per configuration), with the 1-minute load average
# measured right before each benchmark.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
out="${OUT:-$repo/out/scale}"
tools="$repo/wp2/tools"
bin="$here/build/wp2cpp"
SIZES="${SIZES:-10000 50000 99999}"
MODES="${MODES:-dense spread}"
PY_MAX="${PY_MAX:-99999}"
RUNS="${RUNS:-5}"
CELLS="0.005 0.01 0.05 0.1"
REGION_STREAM="${REGION_STREAM:-L-10000-spread}"
export PYTHONDONTWRITEBYTECODE=1

make -C "$here" -s all
mkdir -p "$out"
results="$out/results.csv"
check="$out/correctness.txt"
echo "experiment,dataset,vehicles,mode,rects,rect_side_fraction,index,cell_size,total_ms,upsert_ms,remove_ms,query_ms,queries,examined,cells_visited,peak_size,memory_bytes,matches,load1_before" > "$results"
: > "$check"

# Print "--bbox=w,e,s,n" and one "--center=lon,lat" per centre on a k x k grid over the active bbox.
rect_args() {  # stream k
    python3 - "$tools" "$1" "$2" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import vbb_io
w, e, s, n = vbb_io.active_bounding_box(vbb_io.read_stream(sys.argv[2]))
k = int(sys.argv[3])
print(f"--bbox={w!r},{e!r},{s!r},{n!r}")
for i in range(k):
    for j in range(k):
        print(f"--center={w + (e - w) * (i + 0.5) / k!r},{s + (n - s) * (j + 0.5) / k!r}")
PY
}

run_cpp() {  # stream rects outdir index [cell]
    "$bin" --stream "$1" --rects "$2" --out "$3" --index "$4" ${5:+--cell-size "$5"} > /dev/null
}

same() { cmp -s "$1/matches.csv" "$2/matches.csv" && cmp -s "$1/counts.csv" "$2/counts.csv"; }

correctness() {  # name stream rects vehicles
    local name="$1" stream="$2" rects="$3" n="$4" res="$out/res/$1"
    run_cpp "$stream" "$rects" "$res/cpp-scan" scan
    run_cpp "$stream" "$rects" "$res/cpp-grid-0.01" grid 0.01
    run_cpp "$stream" "$rects" "$res/cpp-grid-0.05" grid 0.05
    local line="$name rects=$(($(wc -l < "$rects") - 1)) matches=$(($(wc -l < "$res/cpp-scan/matches.csv") - 1))"
    for g in 0.01 0.05; do
        if same "$res/cpp-scan" "$res/cpp-grid-$g"; then line+=" grid$g=OK"; else line+=" grid$g=DIFF"; fi
    done
    if [ "$n" -le "$PY_MAX" ]; then
        local t0=$(date +%s.%N)
        python3 "$tools/latest_by.py" "$stream" "$rects" --out "$res/py-scan" > /dev/null
        local secs=$(awk -v a="$t0" -v b="$(date +%s.%N)" 'BEGIN{printf "%.0f", b - a}')
        if same "$res/py-scan" "$res/cpp-scan"; then line+=" python=OK(${secs%.*}s)"; else line+=" python=DIFF"; fi
    else
        line+=" python=SKIPPED"
    fi
    echo "$line" | tee -a "$check"
}

bench() {  # experiment name vehicles mode side_fraction stream rects
    local exp="$1" name="$2" n="$3" mode="$4" side="$5" stream="$6" rects="$7"
    local nrects=$(($(wc -l < "$rects") - 1))
    for cfg in scan $CELLS; do
        local index=grid cell="$cfg"
        [ "$cfg" = scan ] && { index=scan; cell=""; }
        local load=$(cut -d' ' -f1 /proc/loadavg)
        local line=$("$bin" --stream "$stream" --rects "$rects" --index "$index" ${cell:+--cell-size "$cell"} --bench "$RUNS" 2> /dev/null)
        # bench columns: 1 stream,2 index,3 cell,4 run,5 rows,6 snapshots,7 total,8 upsert,9 remove,10 query,
        # 11 upserts,12 removes,13 queries,14 examined,15 cells_visited,16 final,17 peak,18 memory,19 matches
        echo "$line" | awk -F, -v ex="$exp" -v name="$name" -v n="$n" -v mode="$mode" -v r="$nrects" -v side="$side" -v ld="$load" \
            'BEGIN{OFS=","} {print ex,name,n,mode,r,side,$2,$3,$7,$8,$9,$10,$13,$14,$15,$17,$18,$19,ld}' >> "$results"
        echo "  bench $name $index $cell done (load $load)"
    done
}

# ---------- 1-4: scaled streams ----------
for n in $SIZES; do
    for mode in $MODES; do
        name="L-$n-$mode"
        stream="$out/$name.jsonl"
        rects="$out/rects-$name.csv"
        [ -s "$stream" ] || python3 "$tools/scale_data.py" --input "$repo/data/L/vbb_updates.jsonl" --output "$stream" \
            --target-vehicles "$n" --mode "$mode" --seed 42 > "$out/$name.stats.txt"
        mapfile -t args < <(rect_args "$stream" 3)
        python3 "$tools/gen_rectangles.py" "${args[@]}" --output "$rects" --fractions "0.01%,0.1%,1%,5%,10%,50%" > /dev/null
        correctness "$name" "$stream" "$rects" "$n"
        bench scale "$name" "$n" "$mode" "" "$stream" "$rects"
    done
done

# ---------- 5: region size on one stream ----------
stream="$out/$REGION_STREAM.jsonl"
n="$(echo "$REGION_STREAM" | cut -d- -f2)"
mode="$(echo "$REGION_STREAM" | cut -d- -f3)"
mapfile -t args < <(rect_args "$stream" 7)
for side in 0.01 0.05 0.1 0.5; do
    rects="$out/rects-$REGION_STREAM-side$side.csv"
    area="$(python3 -c "print(repr($side * $side))")"
    python3 "$tools/gen_rectangles.py" "${args[@]}" --output "$rects" --fractions "$area" > /dev/null
    correctness "$REGION_STREAM-side$side" "$stream" "$rects" "$n"
    bench region "$REGION_STREAM" "$n" "$mode" "$side" "$stream" "$rects"
done

echo "results: $results"
echo "correctness: $check"
