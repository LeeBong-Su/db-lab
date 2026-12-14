#!/usr/bin/env bash
# 2부 전체 실행: 라운드마다 6개 구성을 순서를 돌려 가며 한 번씩 측정한다.
# 사용: ROUNDS=3 scripts/run_all.sh > results/raw/run_all.log 2>&1
# 호스트 THP 값을 바꾸므로 root로 실행한다. 끝나면 (중간에 실패해도) 원래 값으로 되돌린다.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

ROUNDS=${ROUNDS:-3}
CONFIGS=("8.0 never" "8.0 madvise" "8.0 always" "8.0 tcm" "7.0 never" "7.0 always")

# 데이터 볼륨이 없으면 적재
for v in 8.0 7.0; do
  docker volume inspect "mthp-data-${v/./}" >/dev/null 2>&1 || python3 scripts/bench.py setup "$v"
done

for ((r = 1; r <= ROUNDS; r++)); do
  n=${#CONFIGS[@]}
  for ((i = 0; i < n; i++)); do
    c=${CONFIGS[$(((i + r - 1) % n))]}       # 라운드마다 시작 구성을 한 칸씩 민다
    # shellcheck disable=SC2086
    python3 scripts/bench.py run $c "$r"
  done
done
