#!/bin/bash
# run_all.sh — 전체 시험: 메모리 반환(버전×4구성) → sysbench(버전×4구성 × ROUNDS 라운드, 라운드 안에서 교차)
#   전제: scripts/setup.sh 10.11.7 tcm-data ; scripts/setup.sh 10.11.19 tcm-data-19
#   사용: ROUNDS=3 scripts/run_all.sh > run_all.log 2>&1   (약 1시간 30분)
#   결과: $RESULTS_DIR(기본 results/raw/)의 results.jsonl, sb_results.jsonl → scripts/summarize.py
cd "$(dirname "$0")"
ROUNDS=${ROUNDS:-3}
declare -A VOL=( [10.11.7]=tcm-data [10.11.19]=tcm-data-19 )
CFGS=("tcmalloc tc_default" "tcmalloc tc_aggressive TCMALLOC_AGGRESSIVE_DECOMMIT=true"
      "jemalloc jemalloc" "jemalloc jemalloc_bg MALLOC_CONF=background_thread:true")
for v in 10.11.7 10.11.19; do
  export BENCH_IMAGE=mdb-alloc:$v BENCH_VOL=${VOL[$v]}
  for c in "${CFGS[@]}"; do set -- $c
    echo "### mem $v $2"; BENCH_ALLOC=$1 python3 bench.py "${v}_$2" "${@:3}" 2>&1 | tail -2
  done
done
for r in $(seq 1 "$ROUNDS"); do
  for v in 10.11.7 10.11.19; do
    export BENCH_IMAGE=mdb-alloc:$v BENCH_VOL=${VOL[$v]}
    echo "### sb r$r $v $(uptime | sed 's/.*load average/load/')"
    for c in "${CFGS[@]}"; do set -- $c
      BENCH_ALLOC=$1 python3 sb.py run "${v}_$2" "${@:3}" 2>&1 | tail -1
    done
  done
done
echo "### ALL DONE"
