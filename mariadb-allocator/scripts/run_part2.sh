#!/bin/bash
# run_part2.sh — 2편: glibc 기준선 / jemalloc 튜닝 / jemalloc '스레드 캐시' 가설 (MariaDB 10.11.7)
#   전제: scripts/setup.sh 10.11.7 tcm-data
#   사용: scripts/run_part2.sh [mem|sb|all]   (기본 all)
#         REPS=2 ROUNDS=5 RESULTS_DIR=... scripts/run_part2.sh all > part2.log 2>&1   (약 1시간 40분)
#   순서 편향을 줄이려고 반복/라운드마다 구성 순서를 섞는다(라운드 번호를 시드로 써서 재현 가능).
cd "$(dirname "$0")"
MODE=${1:-all}; REPS=${REPS:-2}; ROUNDS=${ROUNDS:-5}
export BENCH_IMAGE=mdb-alloc:10.11.7 BENCH_VOL=tcm-data
# 주의: bench.py의 docker exec -i가 루프의 표준입력을 먹으므로 각 실행은 < /dev/null로 막는다.
# 형식: "할당자 라벨 [ENV=VAL | --mysqld-옵션 ...]"
REF=("tcmalloc tc_default"
     "jemalloc jemalloc_bg MALLOC_CONF=background_thread:true")
GLIBC=("glibc glibc"
       "glibc glibc_arena4 MALLOC_ARENA_MAX=4"
       "glibc glibc_mmap128k MALLOC_MMAP_THRESHOLD_=131072")
JE_TUNE=("jemalloc jemalloc_bg_na8 MALLOC_CONF=background_thread:true,narenas:8"
         "jemalloc jemalloc_bg_d1s MALLOC_CONF=background_thread:true,dirty_decay_ms:1000"
         "jemalloc jemalloc_bg_na8_d1s MALLOC_CONF=background_thread:true,narenas:8,dirty_decay_ms:1000")
# 가설 검증용(반환 실험만): 쉬는 스레드가 아레나를 안 건드려서 decay가 멈춘다는 1편 분석
JE_THREAD=("jemalloc jemalloc"
           "jemalloc jemalloc_tc0 --thread-cache-size=0"
           "jemalloc jemalloc_pool --thread-handling=pool-of-threads")
MEM_CFGS=("${REF[@]}" "${GLIBC[@]}" "${JE_TUNE[@]}" "${JE_THREAD[@]}")
SB_CFGS=("${REF[@]}" "${GLIBC[@]}" "${JE_TUNE[@]}")

# shuffled SEED 배열이름 → 섞인 순서로 한 줄에 하나씩 출력
shuffled() { local -n a=$2; printf '%s\n' "${a[@]}" | shuf --random-source=<(yes "$1"); }

if [[ $MODE == mem || $MODE == all ]]; then
  for rep in $(seq 1 "$REPS"); do
    while IFS= read -r c; do set -- $c
      echo "### mem rep$rep $2 $(date +%T) $(uptime | sed 's/.*load average/load/')"
      BENCH_REP=$rep BENCH_ALLOC=$1 python3 bench.py "10.11.7_$2" "${@:3}" < /dev/null 2>&1 | tail -1
    done < <(shuffled "mem$rep" MEM_CFGS)
  done
fi
if [[ $MODE == sb || $MODE == all ]]; then
  for r in $(seq 1 "$ROUNDS"); do
    echo "### sb r$r $(date +%T) $(uptime | sed 's/.*load average/load/')"
    while IFS= read -r c; do set -- $c
      SB_ROUND=$r BENCH_ALLOC=$1 python3 sb.py run "10.11.7_$2" "${@:3}" < /dev/null 2>&1 | tail -1
    done < <(shuffled "sb$r" SB_CFGS)
  done
fi
echo "### ALL DONE $(date +%T)"
